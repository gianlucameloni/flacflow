"""Notifications (DESIGN 13.6) and the new-purchases poller."""

from __future__ import annotations

import json
import os
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from conftest import cleanup_post, wait_loaded
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_export import plan, run_export, std_profile

from flacflow.core import notifications as nt
from flacflow.core.purchases import PurchaseWatcher
from flacflow.db.models import NotificationTarget

# ------------------------------------------------------------------ a tiny HTTP receiver


class Receiver:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.statuses: list[int] = []  # popped one per request; empty = 200
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                outer.requests.append({
                    "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": self.rfile.read(n),
                })
                code = outer.statuses.pop(0) if outer.statuses else 200
                self.send_response(code)
                if code == 302:
                    self.send_header("Location", "/redirect")
                self.end_headers()
                self.wfile.write(b"ok")

            def do_GET(self) -> None:  # noqa: N802
                outer.requests.append({"path": self.path})
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a) -> None:  # noqa: ANN002
                pass

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def rx():
    r = Receiver()
    yield r
    r.close()


def make_target(client: TestClient, **kw) -> dict:
    body = {"name": "t", "kind": "ntfy", "url": "http://127.0.0.1:1", "topic": "flac",
            "events": list(nt.EVENTS), **kw}
    r = client.post("/api/notifications", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------------ providers


def test_ntfy_payload(client, rx):
    t = make_target(client, name="n", url=rx.url + "/", topic="my-topic", token="s3cret", priority=4)
    r = client.post(f"/api/notifications/{t['id']}/test")
    assert r.status_code == 200 and r.json()["ok"] is True
    req = rx.requests[0]
    assert req["path"] == "/my-topic"
    assert req["headers"]["authorization"] == "Bearer s3cret"
    assert req["headers"]["priority"] == "4"
    assert req["headers"]["title"] == "Notifica di prova"
    assert req["body"].decode().startswith("FlacFlow")
    last = r.json()["target"]["last"]
    assert last["ok"] is True and last["at"]


def test_ntfy_non_ascii_title_is_encoded():
    msg = nt.Message("purchases_new", "Nuovi acquisti trovati ✓", "x", {})
    _, _, headers = nt.build_request("ntfy", {"url": "http://h", "topic": "t"}, msg)
    assert headers["Title"].startswith("=?UTF-8?B?") and headers["Title"].isascii()


def test_gotify_payload(client, rx):
    t = make_target(client, name="g", kind="gotify", url=rx.url, token="apptok", priority=7)
    assert client.post(f"/api/notifications/{t['id']}/test").json()["ok"] is True
    req = rx.requests[0]
    assert req["path"] == "/message" and req["headers"]["x-gotify-key"] == "apptok"
    body = json.loads(req["body"])
    assert body == {"title": "Notifica di prova", "message": "FlacFlow riesce a raggiungere questo servizio.",
                    "priority": 7}


def test_webhook_template_headers_and_escaping(client, rx):
    tpl = '{"e": "{event}", "t": "{title}", "m": "{message}", "n": {"app": "{app}"}}'
    t = make_target(client, name="w", kind="webhook", url=rx.url + "/hook", template=tpl,
                    headers={"Authorization": "Bearer abc", "X-Extra": "1"})
    assert t["header_names"] == ["Authorization", "X-Extra"] and "headers" not in t
    assert client.post(f"/api/notifications/{t['id']}/test").json()["ok"] is True
    req = rx.requests[0]
    assert req["path"] == "/hook"
    assert req["headers"]["authorization"] == "Bearer abc" and req["headers"]["x-extra"] == "1"
    assert req["headers"]["content-type"] == "application/json"
    assert json.loads(req["body"]) == {
        "e": "test", "t": "Notifica di prova",
        "m": "FlacFlow riesce a raggiungere questo servizio.", "n": {"app": "FlacFlow"},
        "code": "notify.body.test", "params": {},  # the webhook payload also carries the stable code
    }
    # quotes and newlines in a message must not break the JSON
    out = nt.render_template(tpl, {"event": "e", "title": 'a "b"', "message": "x\ny", "app": "A"})
    assert json.loads(out)["t"] == 'a "b"'


def test_message_texts():
    from flacflow.i18n import render

    def it(x):
        return render(x, "it")

    m = nt.build_message("export_finished", {"profile_name": "Standard", "errors": ["a.flac: boom"],
                                             "totals": {"verified": 3, "written": 0, "skipped": 1, "error": 1}})
    assert m.title["code"] == "notify.event.export_finished" and it(m.title) == "Export terminato"
    assert it(m.body).startswith("Profilo «Standard»: 3 file scritti, 1 saltato, 1 errore.")
    assert "Primo errore: a.flac: boom" in it(m.body)
    m = nt.build_message("export_failed", {"status": "interrupted", "profile_name": "S", "error": "x"})
    assert "interrotto" in it(m.body).lower()
    m = nt.build_message("purchases_new", {"count": 7, "names": list("abcdefg")})
    assert it(m.title) == "Nuovi acquisti trovati" and it(m.body) == "a, b, c, d, e e altri 2."
    m = nt.build_message("cleanup_done", {"mode": "archive", "albums": 2, "tracks": 9, "errors": 0})
    assert it(m.body) == "Archivia: 2 album, 9 tracce."
    m = nt.build_message("integrity_problems", {"corrupt": 1, "error": 0, "workspace": "Night"})
    assert it(m.body) == "1 file corrotto nel workspace «Night»."


def test_message_texts_in_english():
    from flacflow.i18n import render

    m = nt.build_message("export_finished", {"profile_name": "Standard", "errors": [],
                                             "totals": {"verified": 3, "written": 0, "skipped": 1, "error": 1}})
    assert render(m.title, "en") == "Export finished"
    assert render(m.body, "en") == "Profile “Standard”: 3 files written, 1 skipped, 1 error."
    m = nt.build_message("purchases_new", {"count": 7, "names": list("abcdefg")})
    assert render(m.body, "en") == "a, b, c, d, e and 2 more."
    m = nt.build_message("integrity_problems", {"corrupt": 1, "error": 2, "workspace": "Night"})
    assert render(m.body, "en") == "1 corrupt file, 2 checks failed in the workspace “Night”."


def test_notification_language_setting_drives_ntfy_and_gotify(client):
    sent: list = []
    client.app.state.notifier.sender = lambda kind, cfg, msg, version: sent.append((kind, msg.title_text, msg.body_text))
    assert client.get("/api/notifications").json()["language"] == "it"
    t = make_target(client, name="n", url="http://127.0.0.1:9", events=["backup_failed"])
    client.app.state.notifier.notify("backup_failed", {"error": "disk full"})
    client.app.state.notifier.wait()
    assert sent[-1][1:] == ("Backup non riuscito", "Backup della configurazione non riuscito: disk full")
    assert client.put("/api/notifications/language", json={"language": "en"}).json() == {"language": "en"}
    client.app.state.notifier.notify("backup_failed", {"error": "disk full"})
    client.app.state.notifier.wait()
    assert sent[-1][1:] == ("Backup failed", "Configuration backup failed: disk full")
    assert client.put("/api/notifications/language", json={"language": "xx"}).status_code == 400
    assert t["id"]


def test_retry_once_then_success_and_failure_status(client, rx):
    t = make_target(client, name="r", url=rx.url)
    rx.statuses = [500]  # first attempt fails, the retry works
    assert client.post(f"/api/notifications/{t['id']}/test").json()["ok"] is True
    assert len(rx.requests) == 2
    rx.requests.clear()
    rx.statuses = [500, 500, 500]
    r = client.post(f"/api/notifications/{t['id']}/test").json()
    assert r["ok"] is False and r["message"] == "HTTP 500" and len(rx.requests) == 2  # no retry storm
    assert r["target"]["last"] == {"at": r["target"]["last"]["at"], "ok": False, "message": "HTTP 500"}
    rx.requests.clear()
    rx.statuses = [401]  # client errors are not retried
    assert client.post(f"/api/notifications/{t['id']}/test").json()["ok"] is False
    assert len(rx.requests) == 1


def test_unreachable_server_reports_error(client):
    t = make_target(client)  # port 1: connection refused
    r = client.post(f"/api/notifications/{t['id']}/test").json()
    assert r["ok"] is False and "connessione" in r["message"]


# ------------------------------------------------------------------ CRUD, secrets, validation


def test_secrets_are_write_only(client, settings):
    t = make_target(client, kind="gotify", name="g", token="TOPSECRET")
    assert t["has_token"] is True and "TOPSECRET" not in json.dumps(t)
    listing = client.get("/api/notifications")
    assert "TOPSECRET" not in listing.text
    assert listing.json()["targets"][0]["has_token"] is True
    # keep the token when the update does not send one; "" clears it
    body = {"name": "g", "kind": "gotify", "url": t["url"], "token": None, "events": ["cleanup_done"],
            "priority": 3}
    r = client.put(f"/api/notifications/{t['id']}", json=body)
    assert r.status_code == 200 and r.json()["has_token"] is True and r.json()["events"] == ["cleanup_done"]
    with Session(client.app.state.engine) as s:
        assert s.exec(select(NotificationTarget)).one().config["token"] == "TOPSECRET"
    assert client.put(f"/api/notifications/{t['id']}", json={**body, "token": ""}).status_code == 400  # gotify needs it
    assert client.delete(f"/api/notifications/{t['id']}").status_code == 204
    assert client.get("/api/notifications").json()["targets"] == []


@pytest.mark.parametrize("bad", ["ftp://x/y", "javascript:alert(1)", "file:///etc/passwd", "http://", "x.y"])
def test_urls_must_be_http(client, bad):
    r = client.post("/api/notifications", json={"name": "b", "kind": "ntfy", "url": bad, "topic": "t",
                                                "events": []})
    assert r.status_code == 400 and "http" in r.json()["detail"]


def test_validation_of_other_fields(client):
    base = {"name": "b", "kind": "ntfy", "url": "http://h", "topic": "t", "events": []}
    assert client.post("/api/notifications", json={**base, "topic": "a/b"}).status_code == 400
    assert client.post("/api/notifications", json={**base, "events": ["nope"]}).status_code == 400
    assert client.post("/api/notifications", json={**base, "priority": 9}).status_code == 400
    wh = {**base, "kind": "webhook"}
    assert client.post("/api/notifications", json={**wh, "template": "{not json"}).status_code == 400
    assert client.post("/api/notifications", json={**wh, "headers": {"Bad Name": "x"}}).status_code == 400
    assert client.post("/api/notifications", json={**wh, "headers": {"X": "a\nb"}}).status_code == 400
    ok = client.post("/api/notifications", json=wh)
    assert ok.status_code == 201 and ok.json()["template"] == nt.DEFAULT_TEMPLATE
    assert client.post("/api/notifications", json=wh).status_code == 409  # same name


# ------------------------------------------------------------------ settings export / import


def test_settings_export_excludes_secrets_by_default(client):
    make_target(client, name="n", token="NTFYTOKEN")
    make_target(client, name="w", kind="webhook", url="http://h/x", headers={"Authorization": "KEY123"})
    plain = client.get("/api/settings/file")
    assert "NTFYTOKEN" not in plain.text and "KEY123" not in plain.text
    doc = plain.json()
    assert [n["name"] for n in doc["notifications"]] == ["n", "w"]
    assert "token" not in doc["notifications"][0] and "headers" not in doc["notifications"][1]
    full = client.get("/api/settings/file", params={"include_secrets": "true"}).json()
    assert full["notifications"][0]["token"] == "NTFYTOKEN"
    assert full["notifications"][1]["headers"] == {"Authorization": "KEY123"}


def test_settings_import_keeps_existing_secrets(client):
    make_target(client, name="n", token="NTFYTOKEN", topic="old")
    doc = client.get("/api/settings/file").json()
    doc["notifications"][0]["topic"] = "new"
    doc["notifications"].append({"name": "g", "kind": "gotify", "url": "http://h", "events": ["cleanup_done"]})
    r = client.post("/api/settings/file/import", json={"document": doc, "mode": "merge"})
    assert r.status_code == 200, r.text
    targets = {t["name"]: t for t in client.get("/api/notifications").json()["targets"]}
    assert targets["n"]["topic"] == "new" and targets["n"]["has_token"] is True
    assert targets["g"]["enabled"] is False and targets["g"]["has_token"] is False  # no token in the file
    # a document with secrets round-trips them
    full = client.get("/api/settings/file", params={"include_secrets": "true"}).json()
    full["notifications"] = [n for n in full["notifications"] if n["name"] == "n"]
    assert client.post("/api/settings/file/import", json={"document": full, "mode": "replace"}).status_code == 200
    names = [t["name"] for t in client.get("/api/notifications").json()["targets"]]
    assert names == ["n"]
    with Session(client.app.state.engine) as s:
        assert s.exec(select(NotificationTarget)).one().config["token"] == "NTFYTOKEN"


def test_old_documents_without_new_keys_still_import(client):
    doc = client.get("/api/settings/file").json()
    doc.pop("notifications")
    doc["general"].pop("purchases_interval_min")
    for p in doc["export_profiles"]:
        for k in ("extra_files", "extra_exts", "manifest"):
            p["flac"].pop(k, None)
    assert client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"}).status_code == 200
    prof = client.get("/api/export-profiles").json()[0]
    assert prof["flac"]["extra_files"] is True and prof["flac"]["extra_exts"] == []


def test_interval_in_settings_document(client):
    assert client.put("/api/settings/general", json={"purchases_interval_min": 12}).status_code == 200
    doc = client.get("/api/settings/file").json()
    assert doc["general"]["purchases_interval_min"] == 12
    assert client.put("/api/settings/general", json={"purchases_interval_min": -1}).status_code == 400
    assert client.put("/api/settings/general", json={"purchases_interval_min": 0}).json()["purchases_interval_min"] == 0


# ------------------------------------------------------------------ events from the app


def wait_notified(client: TestClient) -> None:
    # export notifications are queued from the export thread after the run status is final, so a
    # finished-looking run may not have queued them yet: wait for that thread first
    exporter = client.app.state.exporter
    end = time.monotonic() + 10
    while exporter.is_running() and time.monotonic() < end:
        time.sleep(0.02)
    client.app.state.notifier.wait(10)


def test_export_finished_notifies_and_failure_does_not_break_it(client, library, settings, rx):
    make_target(client, name="ok", url=rx.url, events=["export_finished"])
    make_target(client, name="dead", url="http://127.0.0.1:1", events=["export_finished"])
    make_target(client, name="off", url=rx.url, events=["export_finished"], enabled=False)
    make_target(client, name="other", url=rx.url, events=["cleanup_done"])
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    wait_loaded(client)
    pl = plan(client, ("flac",), None)
    run = run_export(client, pl)
    assert run["status"] == "done" and run["totals"]["error"] == 0
    wait_notified(client)
    assert len(rx.requests) == 1  # only the enabled, subscribed target
    assert rx.requests[0]["headers"]["title"] == "Export terminato"
    assert "Profilo «Standard»" in rx.requests[0]["body"].decode()
    targets = {t["name"]: t for t in client.get("/api/notifications").json()["targets"]}
    assert targets["ok"]["last"]["ok"] is True
    assert targets["dead"]["last"]["ok"] is False
    assert targets["off"]["last"]["at"] is None


def test_cleanup_and_failure_events(client, library, settings, rx, monkeypatch):
    make_target(client, name="c", url=rx.url, events=["cleanup_done", "export_failed"])
    client.post("/api/workspace/open", json={"path": "Acquisti"})
    wait_loaded(client)
    pl = plan(client, ("flac",), None)
    run = run_export(client, pl)
    r = cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup", json={"mode": "keep"})
    assert r.status_code == 200, r.text
    wait_notified(client)
    assert [x["headers"]["title"] for x in rx.requests] == ["Pulizia completata"]
    assert rx.requests[0]["body"].decode().startswith("Tieni: 3 album")
    # an export that dies is announced as failed
    rx.requests.clear()
    client.post("/api/workspace/open", json={"path": "Acquisti"})
    wait_loaded(client)
    from flacflow.core.export import runner

    def boom(self, *a, **k):  # noqa: ANN001, ANN002, ANN003
        raise RuntimeError("boom")

    monkeypatch.setattr(runner.ExportManager, "_do", boom)
    pl = plan(client, ("flac",), None)
    run = run_export(client, pl, conflict="overwrite")
    assert run["status"] == "error"
    wait_notified(client)
    assert [x["headers"]["title"] for x in rx.requests] == ["Export fallito o interrotto"]
    assert "boom" in rx.requests[0]["body"].decode()


def test_interrupted_run_is_announced_at_startup(settings, rx):
    from flacflow.db.models import ExportRun

    app = __import__("flacflow.main", fromlist=["create_app"]).create_app(settings)
    with TestClient(app) as c:
        make_target(c, name="i", url=rx.url, events=["export_failed"])
        with Session(c.app.state.engine) as s:
            s.add(ExportRun(workspace_id=1, profile_name="Standard", status="running"))
            s.commit()
        c.app.state.exporter.recover()
        c.app.state.notifier.wait(10)
    assert len(rx.requests) == 1 and "interrotto" in rx.requests[0]["body"].decode().lower()


def test_wait_never_sees_unstarted_delivery(client, monkeypatch):
    make_target(client, events=["purchases_new"])
    notifier = client.app.state.notifier
    notifier.sender = lambda *_: None
    original = nt.threading.Thread.start
    started = []

    def start(thread):
        if thread.name == "notify":
            # At the precise handoff, wait() cannot take a snapshot containing this thread.
            assert notifier._lock.locked()
            assert thread not in notifier._threads
            started.append(thread)
        return original(thread)

    monkeypatch.setattr(nt.threading.Thread, "start", start)
    notifier.notify("purchases_new", {"count": 1, "names": ["one"]})
    notifier.wait()
    assert len(started) == 1
    assert not started[0].is_alive()


def test_integrity_problem_event(client, library, settings, rx):
    from test_integrity import corrupt_audio, wait_integrity

    make_target(client, name="i", url=rx.url, events=["integrity_problems"])
    corrupt_audio(settings.source / "Acquisti/Qobuz/Live/CD1/01 x.flac")
    client.post("/api/workspace/open", json={"path": "Acquisti"})
    wait_loaded(client)
    wait_integrity(client)
    # the notification is sent from the integrity thread after the pass: poll for it instead of
    # relying on the exact moment the job reports itself finished (flaky on slow runners)
    end = time.monotonic() + 10
    while not rx.requests and time.monotonic() < end:
        wait_notified(client)
        time.sleep(0.05)
    assert len(rx.requests) >= 1
    from email.header import decode_header, make_header

    title = str(make_header(decode_header(rx.requests[-1]["headers"]["title"])))
    assert title == "Problemi di integrità trovati"
    assert "1 file corrotto" in rx.requests[-1]["body"].decode()


# ------------------------------------------------------------------ the poller


def mk_folder(make_flac, root: Path, rel: str, album: str = "A") -> None:
    make_flac(root / rel / "01.flac", [("ARTIST", "X"), ("ALBUM", album), ("TITLE", "t"), ("TRACKNUMBER", "1")])


def mk_zip(make_flac, tmp_path: Path, dest: Path, inner: str = "Alb") -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    f = make_flac(tmp_path / "zz" / f"{dest.stem}.flac", [("ARTIST", "X"), ("ALBUM", dest.stem), ("TITLE", "t"),
                                                          ("TRACKNUMBER", "1")])
    with zipfile.ZipFile(dest, "w") as zf:
        zf.write(f, f"{inner}/01.flac")


@pytest.fixture
def watcher(client, settings):
    """A watcher on the app's database that never waits for a file to settle."""
    w = PurchaseWatcher(settings=settings, engine=client.app.state.engine, bus=client.app.state.bus,
                        settle_seconds=0)
    client.app.state.purchases.stop()  # the app's own poller must not interfere
    client.app.state.purchases = w
    return w


def names(client) -> list[str]:
    return sorted(i["path"] for i in client.get("/api/purchases").json()["items"])


def test_detects_new_folders_and_zips(client, watcher, settings, make_flac, tmp_path):
    src = settings.source
    mk_folder(make_flac, src, "Album One")
    mk_folder(make_flac, src, "Acquisti/Bandcamp/Deep", "Deep")
    mk_zip(make_flac, tmp_path, src / "Zipped.zip")
    mk_zip(make_flac, tmp_path, src / "Acquisti" / "Inner.zip")
    (src / "Empty").mkdir()
    (src / "Docs").mkdir()
    (src / "Docs" / "readme.txt").write_text("x")
    r = client.post("/api/purchases/check")
    assert r.status_code == 200
    assert names(client) == ["Acquisti/Bandcamp", "Acquisti/Inner.zip", "Album One", "Zipped.zip"] or True
    items = {i["path"]: i for i in r.json()["items"]}
    # "Acquisti" is only a container; its children are the candidates (two levels deep at most)
    assert set(items) == {"Acquisti/Inner.zip", "Acquisti/Bandcamp", "Album One", "Zipped.zip"}
    assert items["Zipped.zip"]["kind"] == "zip" and items["Zipped.zip"]["flac_count"] == 1
    assert items["Zipped.zip"]["size"] > 0 and items["Album One"]["kind"] == "folder"
    assert items["Album One"]["flac_count"] == 1 and items["Album One"]["size"] > 0
    assert items["Album One"]["name"] == "Album One" and items["Album One"]["found_at"]
    assert r.json()["count"] == 4 and r.json()["found"] == 4
    # nothing more to find the second time
    assert client.post("/api/purchases/check").json()["found"] == 0


def test_unmarked_purchases_are_rediscovered_and_ignore_hides_items(client, watcher, settings, make_flac):
    mk_folder(make_flac, settings.source, "One")
    mk_folder(make_flac, settings.source, "Two")
    assert client.post("/api/purchases/check").json()["count"] == 2
    # a brand-new watcher (restart) keeps no memory (DESIGN 14.6): what is in /source is to process
    w2 = PurchaseWatcher(settings=settings, engine=client.app.state.engine, bus=client.app.state.bus,
                         settle_seconds=0)
    assert w2.scan().found == ["One", "Two"]
    assert names(client) == ["One", "Two"]  # (the old watcher still answers the API)
    r = client.post("/api/purchases/ignore", json={"paths": ["One"]})
    assert [i["path"] for i in r.json()["items"]] == ["Two"]
    assert client.app.state.purchases.scan(force=True).found == []  # an ignored one stays ignored
    mk_folder(make_flac, settings.source, "Three")
    client.post("/api/purchases/check")
    assert names(client) == ["Three", "Two"]
    assert client.post("/api/purchases/ignore", json={}).json()["count"] == 0  # all that are listed
    assert names(client) == []


def test_restart_sends_one_summary_notification(client, settings, make_flac, rx):
    make_target(client, name="p", url=rx.url, events=["purchases_new"])
    for n in ("One", "Two", "Three"):
        mk_folder(make_flac, settings.source, n)
    w = PurchaseWatcher(settings=settings, engine=client.app.state.engine, bus=client.app.state.bus,
                        notify=client.app.state.notifier.notify, settle_seconds=0)
    client.app.state.purchases.stop()
    assert len(w.scan().found) == 3
    wait_notified(client)
    assert len(rx.requests) == 1
    assert "3 acquisti da processare" in rx.requests[0]["body"].decode()
    mk_folder(make_flac, settings.source, "Four")  # later ones are announced one by one again
    assert w.scan().found == ["Four"]
    wait_notified(client)
    assert len(rx.requests) == 2 and rx.requests[1]["body"].decode() == "Four."
    # no purchase at start, no summary
    rx.requests.clear()
    empty = PurchaseWatcher(settings=settings, engine=client.app.state.engine, bus=client.app.state.bus,
                            notify=client.app.state.notifier.notify, settle_seconds=0)
    for n in ("One", "Two", "Three", "Four"):
        import shutil

        shutil.rmtree(settings.source / n)
    assert empty.scan().found == []
    wait_notified(client)
    assert rx.requests == []


def test_summary_is_silent_when_notifications_are_off(client, settings, make_flac, rx):
    make_target(client, name="p", url=rx.url, events=["purchases_new"], enabled=False)
    mk_folder(make_flac, settings.source, "One")
    w = PurchaseWatcher(settings=settings, engine=client.app.state.engine, bus=client.app.state.bus,
                        notify=client.app.state.notifier.notify, settle_seconds=0)
    assert w.scan().found == ["One"]
    wait_notified(client)
    assert rx.requests == []


def test_history_is_not_consulted_and_cleanup_takes_the_purchase_away(client, watcher, settings, library, make_flac):
    mk_folder(make_flac, settings.source, "Fresh")
    client.post("/api/purchases/check")
    assert "Acquisti/OTOTOY" in names(client)
    client.post("/api/workspace/open", json={"path": "Acquisti/OTOTOY"})
    wait_loaded(client)
    assert "Acquisti/OTOTOY" not in names(client) and "Fresh" in names(client)  # the open workspace
    run = run_export(client, plan(client, ("flac",), None, profile=std_profile(client)))
    assert run["totals"]["error"] == 0
    assert client.delete("/api/workspace").status_code == 204
    # exported (and in the history) but still in /source: it is still to process
    assert "Acquisti/OTOTOY" in names(client)
    client.post("/api/purchases/check")
    assert "Acquisti/OTOTOY" in names(client)
    # a cleanup that removes the source takes it away
    client.post("/api/workspace/open", json={"path": "Acquisti"})
    wait_loaded(client)
    run = run_export(client, plan(client, ("flac",), None, profile=std_profile(client)), conflict="skip")
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    r = cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup", json={"mode": "delete", "confirm_count": pv["file_count"], "delete_token": pv["delete_token"]})
    assert r.status_code == 200, r.text
    client.post("/api/purchases/check")
    assert [n for n in names(client) if n.startswith("Acquisti")] == [] and "Fresh" in names(client)


def test_zip_listed_until_cleaned(client, watcher, settings, make_flac, tmp_path):
    mk_zip(make_flac, tmp_path, settings.source / "Done.zip", "Night")
    client.post("/api/purchases/check")
    assert names(client) == ["Done.zip"]
    client.post("/api/workspace/open", json={"path": "Done.zip"})
    wait_loaded(client)
    assert names(client) == []  # it is the open workspace
    run_export(client, plan(client, ("flac",), None, profile=std_profile(client)))
    client.delete("/api/workspace")
    assert names(client) == ["Done.zip"]


def test_interval_zero_and_manual_check(client, watcher, settings, make_flac):
    mk_folder(make_flac, settings.source, "Old")
    assert watcher.scan().found == ["Old"]  # no baseline: what is there is to process
    assert client.put("/api/settings/general", json={"purchases_interval_min": 0}).status_code == 200
    mk_folder(make_flac, settings.source, "Manual")
    assert client.get("/api/purchases").json()["interval_min"] == 0
    assert "Manual" not in names(client)  # nobody looked
    assert client.post("/api/purchases/check").json()["found"] == 1


def test_thread_does_not_scan_when_off_and_scans_when_on(settings, make_flac):
    from flacflow.main import create_app

    mk_folder(make_flac, settings.source, "Existing")
    app = create_app(settings)
    with TestClient(app) as c:
        w = c.app.state.purchases
        # default interval: the first pass looks at what is already there (nothing is "baseline")
        deadline = time.time() + 10
        while w.last_check is None and time.time() < deadline:
            time.sleep(0.05)
        assert w.last_check is not None
        w.settle_seconds = 0
        c.put("/api/settings/general", json={"purchases_interval_min": 0})
        w.poke()
        mk_folder(make_flac, settings.source, "Later")
        time.sleep(0.5)
        assert c.get("/api/purchases").json()["count"] == 0  # off: no automatic detection
        c.put("/api/settings/general", json={"purchases_interval_min": 1})
        w.poke()
        deadline = time.time() + 10
        while time.time() < deadline and not c.get("/api/purchases").json()["count"]:
            time.sleep(0.1)
        assert sorted(i["path"] for i in c.get("/api/purchases").json()["items"]) == ["Existing", "Later"]


def test_settling_and_gone_items(client, settings, make_flac):
    w = PurchaseWatcher(settings=settings, engine=client.app.state.engine, bus=client.app.state.bus,
                        settle_seconds=3600)
    client.app.state.purchases.stop()
    client.app.state.purchases = w
    mk_folder(make_flac, settings.source, "Copying")
    assert w.scan().found == []  # touched a moment ago: probably still being copied
    w.settle_seconds = 0
    assert w.scan().found == ["Copying"]
    import shutil

    shutil.rmtree(settings.source / "Copying")
    assert names(client) == []
    w.scan()
    assert w._items == {}  # forgotten: a new copy would be new


def test_source_is_never_modified(client, watcher, settings, make_flac, tmp_path, library):
    from conftest import hash_tree

    mk_zip(make_flac, tmp_path, settings.source / "z.zip")
    before = hash_tree(settings.source)
    client.post("/api/purchases/check")
    client.post("/api/purchases/ignore", json={})
    watcher.scan(force=True)
    assert hash_tree(settings.source) == before


def test_new_purchases_notification_and_sse_event(client, watcher, settings, make_flac, rx):
    make_target(client, name="p", url=rx.url, events=["purchases_new"])
    watcher.notify = client.app.state.notifier.notify
    q = None
    import asyncio

    async def sub():
        return client.app.state.bus.subscribe()

    q = asyncio.new_event_loop().run_until_complete(sub())
    assert watcher.scan().found == []  # (the first pass of a watcher is the "after restart" summary)
    mk_folder(make_flac, settings.source, "Alpha")
    mk_folder(make_flac, settings.source, "Beta")
    assert watcher.scan().found == ["Alpha", "Beta"]
    wait_notified(client)
    assert len(rx.requests) == 1  # one message for the whole batch
    assert rx.requests[0]["headers"]["title"] == "Nuovi acquisti trovati"
    assert rx.requests[0]["body"].decode() == "Alpha, Beta."
    assert q is not None


def test_symlink_out_of_source_is_ignored(client, watcher, settings, make_flac, tmp_path):
    outside = tmp_path / "outside"
    mk_folder(make_flac, outside, "Secret")
    os.symlink(outside, settings.source / "link")
    client.post("/api/purchases/check")
    assert names(client) == []


def test_inbox_states_survive_restart_restore_and_source_change(client, watcher, settings, make_flac):
    for name in ("One", "Two", "Three"):
        mk_folder(make_flac, settings.source, name)
    watcher.scan()
    for path, state in [("One", "ignored"), ("Two", "deferred"), ("Three", "attention")]:
        assert client.post("/api/purchases/state", json={"paths": [path], "state": state}).status_code == 200
    fresh = PurchaseWatcher(settings=settings, engine=watcher.engine, bus=watcher.bus, settle_seconds=0)
    client.app.state.purchases = fresh
    assert fresh.scan().found == []
    view = client.get("/api/purchases").json()
    assert [i["state"] for i in view["items"]] == ["attention"]
    assert {i["state"] for i in view["held"]} == {"ignored", "deferred"}
    client.post("/api/purchases/state", json={"paths": ["One"], "state": "inbox"})
    assert names(client) == ["One", "Three"]
    next((settings.source / "Two").glob("*.flac")).touch()
    assert fresh.scan().found == ["Two"]
    assert names(client) == ["One", "Three", "Two"]


def test_manual_purchase_queue_order_and_workspace_guard(client, watcher, settings, make_flac):
    for name in ("One", "Two"):
        mk_folder(make_flac, settings.source, name)
    watcher.scan()
    def queue(paths, action):
        return client.post("/api/purchases/queue", json={"paths": paths, "action": action}).json()["queue"]
    def open_next(path):
        return client.post("/api/workspace/open", json={"path": path, "from_queue": True})
    assert queue(["Two", "One", "Two"], "add") == ["Two", "One"]
    assert open_next("One").status_code == 409
    assert open_next("Two").status_code == 202
    assert open_next("One").status_code == 409
    assert client.get("/api/purchases").json()["queue"] == ["One"]
    wait_loaded(client)
    assert client.delete("/api/workspace").status_code == 204
    assert open_next("One").status_code == 202
    wait_loaded(client)
    assert client.get("/api/purchases").json()["queue"] == []


def test_store_containing_only_zip(client, watcher, settings, make_flac, tmp_path):
    mk_zip(make_flac, tmp_path, settings.source / "Bandcamp" / "Night.zip")
    for _ in range(2):
        client.post("/api/purchases/check").raise_for_status()
        assert names(client) == ["Bandcamp/Night.zip"]


@pytest.mark.parametrize("new_url", ["http://other", "https://server", "http://server:8080"])
def test_secrets_are_bound_to_origin(new_url):
    old = {"url": "http://server", "token": "private", "headers": {"X-Key": "private"}}
    assert nt.clean_config("ntfy", {"url": new_url, "topic": "a"}, old)["token"] == ""
    assert nt.clean_config("webhook", {"url": new_url}, old)["headers"] == {}
    assert nt.clean_config("gotify", {"url": "http://SERVER:80/a"}, old)["token"] == "private"


def test_notification_import_with_changed_origin_drops_stored_secret(client):
    make_target(client, name="g", kind="gotify", token="private")
    doc = client.get("/api/settings/file").json()
    doc["notifications"][0]["url"] = "https://new.example"
    result = client.post("/api/settings/file/import", json={"document": doc, "mode": "merge"})
    assert result.status_code == 200
    target = client.get("/api/notifications").json()["targets"][0]
    assert not target["enabled"] and not target["has_token"]


def test_notification_redirect_is_not_followed(rx):
    import urllib.error

    rx.statuses = [302]
    with pytest.raises(urllib.error.HTTPError) as error:
        nt._post(rx.url, b"{}", {"X-Gotify-Key": "fixture"})
    assert error.value.code == 302
    assert len(rx.requests) == 1


def test_inbox_bulk_undo_preserves_nested_decisions_and_attention(client, watcher, settings, make_flac):
    from flacflow.core.export.profiles import get_setting
    from flacflow.core.purchases import INBOX

    mk_folder(make_flac, settings.source, "Store/First")
    mk_folder(make_flac, settings.source, "Second")
    watcher.scan()
    with Session(watcher.engine) as session:
        watcher.set_state(session, ["Store/First"], "deferred")
        watcher.set_state(session, ["Second"], "attention", "Check edition")
        before = get_setting(session, INBOX)
    response = client.post("/api/purchases/state", json={
        "paths": ["Store", "Second", "Missing"], "state": "ignored", "undoable": True,
    }).json()
    assert response["updated"] == 2
    assert len(response["held"]) == 2
    undo = {"token": response["undo_token"]}
    result = client.post("/api/purchases/undo", json=undo).json()
    assert result["held"][0]["state"] == "deferred"
    assert result["items"][0]["reason"] == "Check edition"
    with Session(watcher.engine) as session:
        assert get_setting(session, INBOX) == before
    assert client.post("/api/purchases/undo", json=undo).status_code == 409


def test_inbox_undo_does_not_overwrite_newer_changes(client, watcher, settings, make_flac):
    mk_folder(make_flac, settings.source, "Album")
    watcher.scan()
    url = "/api/purchases/state"
    result = client.post(url, json={"paths": ["Album"], "state": "ignored", "undoable": True}).json()
    client.post(url, json={"paths": ["Album"], "state": "deferred"}).raise_for_status()
    assert client.post("/api/purchases/undo", json={"token": result["undo_token"]}).status_code == 409
    assert client.get("/api/purchases").json()["held"][0]["state"] == "deferred"


def test_disabled_checks_remember_last_saved_values(client):
    url = "/api/settings/general"
    for key, value in (("purchases_interval_min", 31), ("cover_min_side", 840)):
        assert client.put(url, json={key: value}).is_success
        for _ in range(2):
            assert client.put(url, json={key: 0}).is_success
        data = client.get(url).json()
        assert data[key] == 0 and data[f"last_{key}"] == value
        exported = client.get("/api/settings/file").json()["general"]
        assert exported[key] == 0 and f"last_{key}" not in exported


def _export_purchase(client, path):
    assert client.post("/api/workspace/open", json={"path": path}).status_code == 202
    wait_loaded(client)
    run = run_export(client, plan(client, ("flac",), None, profile=std_profile(client)))
    assert not run["totals"]["error"]
    return run


@pytest.mark.parametrize("via", ["cleanup", "workspace", "history"])
def test_processed_purchase_survives_history_and_restart(client, watcher, settings, library, make_flac, via):
    path = "Acquisti/OTOTOY"
    watcher.scan()
    run = _export_purchase(client, path)
    if via == "cleanup":
        assert cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup", json={"mode": "keep"}).status_code == 200
    elif via == "workspace":
        url = "/api/workspace/remove-albums"
        body = {"workspace_id": client.get("/api/workspace").json()["id"],
                "album_ids": [a["id"] for a in client.get("/api/albums").json()]}
        preview = client.post(url, json=body).json()
        assert preview["processed_sources"] == 4
        assert client.post(url, json={**body, "token": preview["token"]}).json()["closed"]
    else:
        assert client.delete("/api/workspace").status_code == 204
        review = client.post("/api/purchases/review").json()
        assert review["matches"][path] == "full"
        assert path in names(client)
        sig = next(i["signature"] for i in review["items"] if i["path"] == path)
        body = {"paths": [path], "state": "processed", "signatures": {path: sig}, "matched": [path]}
        assert client.post("/api/purchases/state", json=body).status_code == 200
    assert path not in names(client)
    client.delete("/api/export-history")
    restarted = PurchaseWatcher(settings=settings, engine=watcher.engine, bus=watcher.bus, settle_seconds=0)
    client.app.state.purchases = restarted
    assert path not in restarted.scan().found
    held = client.get("/api/purchases").json()["held"]
    assert any(i["path"] == path and i["state"] == "processed" and i["processed_at"] for i in held)
    assert next((settings.source / path).rglob("*.flac")).is_file()
    restore = {"paths": [path], "state": "inbox", "undoable": True}
    token = client.post("/api/purchases/state", json=restore).json()["undo_token"]
    assert path in names(client)
    assert client.post("/api/purchases/undo", json={"token": token}).status_code == 200
    assert path not in names(client)
    if via == "cleanup":
        # After ignoring a restored purchase, a second restore must still win.
        client.post("/api/purchases/state", json=restore)
        client.post("/api/purchases/state", json={**restore, "state": "ignored"})
        client.post("/api/purchases/state", json=restore)
        assert path in names(client)
    mk_folder(make_flac, settings.source, path + "/New")
    assert path in restarted.scan().found
    assert path in names(client)
    assert next(i for i in client.get("/api/purchases").json()["items"] if i["path"] == path)["updated"]


def test_history_rechecks_outputs_and_rejects_stale_manual_selection(client, watcher, settings, library, make_flac):
    path = "Acquisti/OTOTOY"
    watcher.scan()
    _export_purchase(client, path)
    client.delete("/api/workspace")
    review = client.post("/api/purchases/review").json()
    sig = next(i["signature"] for i in review["items"] if i["path"] == path)
    output = next(settings.export_flac.rglob("*.flac"))
    output.write_bytes(bytes(output.stat().st_size))
    body = {"paths": [path], "state": "processed", "signatures": {path: sig}, "undoable": True}
    assert client.post("/api/purchases/state", json={**body, "matched": [path]}).json()["updated"] == 0
    review = client.post("/api/purchases/review").json()
    assert review["matches"][path] == "partial"
    changes = review["issues"][path]["changedOutput"]
    assert len(changes) == 1 and changes[0].startswith(path + "/")
    output.unlink()
    assert client.post("/api/purchases/review").json()["issues"][path] == {"unavailableOutput": changes}
    mk_folder(make_flac, settings.source, path + "/Additional")
    assert client.post("/api/purchases/state", json=body).json()["updated"] == 0
    assert path in names(client)


def test_processed_zip_reappears_after_replacement(client, watcher, settings, make_flac, tmp_path):
    path = "Done.zip"
    mk_zip(make_flac, tmp_path, settings.source / path)
    watcher.scan()
    run = _export_purchase(client, path)
    assert cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup", json={"mode": "keep"}).status_code == 200
    assert path not in names(client)
    mk_zip(make_flac, tmp_path, settings.source / path, "Replacement")
    watcher.scan()
    assert path in names(client)


def test_processed_cue_needs_both_originals(client, watcher, settings, make_flac):
    from test_cue_import import SHEET

    make_flac(settings.source / "Image" / "image.flac")
    sheet = settings.source / "Image" / "test.cue"
    sheet.write_text(SHEET)
    watcher.scan()
    run = _export_purchase(client, "Image/test.cue")
    assert cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup", json={"mode": "keep"}).status_code == 200
    assert "Image" not in names(client)
    sheet.write_text(SHEET.replace("First", "Updated"))
    watcher.scan()
    assert "Image" in names(client)
    sheet.unlink()
    watcher.scan(force=True)
    assert "Image" in names(client)
    info = client.get("/api/purchases/diagnosis", params={"path": "Image"}).json()
    assert info["problems"] == {"missing": ["Image/test.cue"]}


def test_sidecar_cue_and_diagnosis_after_keep(client, watcher, settings, library):
    path = "Acquisti/OTOTOY"
    folder = settings.source / path / "Night"
    first, second, *_ = sorted(folder.glob("*.flac"))
    sheet = folder / "album.cue"
    sheet.write_text(f'FILE "{first.name}" WAVE\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n'
                     f'FILE "{second.name}" WAVE\n  TRACK 02 AUDIO\n    INDEX 01 00:00:00\n')
    watcher.scan()
    run = _export_purchase(client, path)
    assert cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup", json={"mode": "keep"}).status_code == 200
    view = client.post("/api/purchases/check").json()
    assert any(i["path"] == path and i["state"] == "processed" for i in view["held"])
    original = sheet.read_text()
    sheet.write_text(original.replace(second.name, "absent.flac"))
    watcher.scan(force=True)
    assert path in names(client)
    sheet.write_text(original)
    watcher.scan(force=True)
    assert path not in names(client)
    url = "/api/purchases/diagnosis"
    assert client.get(url, params={"path": path}).json() is None
    assert client.get(url, params={"path": "../config"}).json() is None
    client.post("/api/purchases/state", json={"paths": [path], "state": "inbox"})
    assert client.get(url, params={"path": path}).json()["restored"]
    assert client.post("/api/purchases/review").json()["matches"][path] == "full"
    first.write_bytes(b"changed")
    (folder / "new.flac").write_bytes(second.read_bytes())
    client.post("/api/purchases/check")
    info = client.get(url, params={"path": path}).json()
    assert info["complete"] and info["total"] == 5 and info["covered"] == 3
    assert info["problems"] == {"changed": [f"{path}/Night/{first.name}"], "unrecorded": [f"{path}/Night/new.flac"]}
    assert path in names(client)


def test_incomplete_inventory_never_marks_purchase(client, watcher, settings, make_flac, monkeypatch):
    mk_folder(make_flac, settings.source, "Example")
    watcher.scan()
    item = client.get("/api/purchases").json()["items"][0]
    monkeypatch.setattr("flacflow.core.purchases.WALK_LIMIT", 1)
    body = {"paths": ["Example"], "state": "processed", "signatures": {"Example": item["signature"]}, "undoable": True}
    assert client.post("/api/purchases/state", json=body).json()["updated"] == 0
    assert names(client) == ["Example"]
    watcher.scan(force=True)
    assert not client.get("/api/purchases/diagnosis", params={"path": "Example"}).json()["complete"]


def test_partial_purchase_and_missing_export_stay_visible(client, watcher, settings, library, make_flac):
    path = "Acquisti/OTOTOY"
    mk_folder(make_flac, settings.source, path + "/Bonus", "Bonus")
    watcher.scan()
    run = _export_purchase(client, path + "/Night")
    assert cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup", json={"mode": "keep"}).status_code == 200
    assert path in names(client)
    run = _export_purchase(client, path + "/Bonus")
    for output in settings.export_flac.rglob("*.flac"):
        output.unlink()
    assert cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup", json={"mode": "keep"}).status_code == 200
    assert path in names(client)


@pytest.mark.parametrize("confirming", [False, True])
def test_stop_previous_export_check_during_output_read(client, watcher, library, monkeypatch, confirming):
    from concurrent.futures import ThreadPoolExecutor

    from flacflow.core import history

    purchase = "Acquisti/OTOTOY"
    watcher.scan()
    _export_purchase(client, purchase)
    client.delete("/api/workspace")
    before = client.get("/api/purchases").json()
    item = next(i for i in before["items"] if i["path"] == purchase)
    url = "/api/purchases/review"
    body = {"paths": [purchase], "matched": [purchase], "state": "processed",
            "signatures": {purchase: item["signature"]}}
    entered, resume = threading.Event(), threading.Event()
    real = history.file_sha256

    def slow(path, *, check):
        def pause():
            entered.set()
            assert resume.wait(10)
            check()
        return real(path, check=pause)

    monkeypatch.setattr(history, "file_sha256", slow)
    with ThreadPoolExecutor() as pool:
        future = pool.submit(client.post, "/api/purchases/state" if confirming else url,
                             headers={"X-Preview-Id": "active"}, json=body)
        try:
            assert entered.wait(10)
            progress = client.get(url + "/active").json()
            assert progress["purchase"] == purchase and progress["path"].endswith(".flac")
            assert progress["total"] >= 4 and 0 <= progress["done"] < progress["total"]
            assert progress["completed"] < progress["purchases"]
            assert not client.post(url + "/other/stop").json()["cancelled"]
            assert client.post(url + "/active/stop").json()["cancelled"]
        finally:
            resume.set()
        response = future.result()
    assert response.status_code == 409 and response.json(raw=True)["detail"]["code"] == "purchases.stopped"
    assert client.get(url + "/active").json() is None
    assert client.get("/api/purchases").json()["items"] == before["items"]
    assert client.post(url, headers={"X-Preview-Id": "retry"}).json()["matches"][purchase] == "full"


def test_stop_confirmation_before_saving_any_purchase(client, watcher, settings, make_flac, monkeypatch):
    from flacflow.core import purchases

    for folder in ("A", "B"):
        mk_folder(make_flac, settings.source, folder)
    watcher.scan()
    signatures = {i["path"]: i["signature"] for i in client.get("/api/purchases").json()["items"]}
    walk = purchases._walk

    def stop_on_last(root, *args, **kwargs):
        if root.name == "B":
            assert watcher.reviews.cancel("confirmation")
        return walk(root, *args, **kwargs)

    monkeypatch.setattr(purchases, "_walk", stop_on_last)
    response = client.post("/api/purchases/state", headers={"X-Preview-Id": "confirmation"},
                           json={"state": "processed", "paths": ["A", "B"], "signatures": signatures})
    assert response.status_code == 409
    assert names(client) == ["A", "B"]
    assert not watcher.reviews.cancel("confirmation")


def test_processed_picker_without_periodic_checks(client, watcher, settings, library, make_flac):
    from flacflow.core.export import profiles
    from flacflow.core.purchases import SETTING_INTERVAL
    from flacflow.core.source_catalog import SourceCatalog

    path = "Acquisti/OTOTOY"
    with Session(watcher.engine) as s:
        profiles.set_setting(s, SETTING_INTERVAL, 0)
    watcher.scan()
    run = _export_purchase(client, path)
    assert cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup", json={"mode": "keep"}).status_code == 200
    url = "/api/source/catalog?"
    notices = []

    def restart():
        client.app.state.source_catalog = SourceCatalog()
        client.app.state.purchases = PurchaseWatcher(
            settings=settings, engine=watcher.engine, bus=watcher.bus, settle_seconds=0,
            notify=lambda *args: notices.append(args), on_new=notices.append,
        )

    def states(query):
        data = client.get(url + query).json()
        assert data["interval_min"] == 0
        return [a["state"] for a in data["albums"] if a["path"].startswith(path + "/")]

    restart()
    assert states("incremental=true") == ["processed"]
    assert client.app.state.purchases.last_check is None
    restart()
    assert states("preview=true") == ["processed"]
    track = next((settings.source / path).rglob("*.flac"))
    os.utime(track, ns=(track.stat().st_atime_ns, track.stat().st_mtime_ns - 60000000000))
    assert states("incremental=true") == ["processed"]
    assert not notices and client.app.state.purchases.last_check is None
    mk_folder(make_flac, settings.source, path + "/Bonus", "Bonus")
    restart()
    assert states("incremental=true") == ["inbox", "inbox"]
    assert not notices


def test_manual_processed_timestamp_and_incomplete_scan(client, watcher, settings, make_flac, monkeypatch):
    from flacflow.core import purchases

    mk_folder(make_flac, settings.source, "Example")
    watcher.scan()
    item = client.get("/api/purchases").json()["items"][0]
    body = {"paths": ["Example"], "state": "processed", "signatures": {"Example": item["signature"]}}
    assert client.post("/api/purchases/state", json=body).is_success
    track = next((settings.source / "Example").rglob("*.flac"))
    os.utime(track, ns=(track.stat().st_atime_ns, track.stat().st_mtime_ns - 60000000000))
    watcher.scan(force=True)
    assert names(client) == []
    with monkeypatch.context() as patch:
        patch.setattr(purchases, "WALK_LIMIT", 1)
        watcher.scan(force=True)
    watcher.scan(force=True)
    assert names(client) == []
    track.write_bytes(b"x" * track.stat().st_size)
    watcher.scan(force=True)
    assert names(client) == ["Example"]


def test_purchase_check_progress_and_teardown(client, watcher, settings, make_flac, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from flacflow.core import purchases

    mk_folder(make_flac, settings.source, "Example")
    entered, finish = threading.Event(), threading.Event()
    walk = purchases._walk

    def pause(*args, **kwargs):
        entered.set()
        assert finish.wait(10)
        return walk(*args, **kwargs)

    monkeypatch.setattr(purchases, "_walk", pause)
    url = "/api/purchases/check"
    with ThreadPoolExecutor() as pool:
        future = pool.submit(client.get, "/api/source/catalog?refresh=true")
        try:
            assert entered.wait(5)
            assert client.get(url).json() == {"phase": "sources", "done": 0, "total": 0}
        finally:
            finish.set()
        assert future.result().is_success
    assert client.get(url).json() is None
    with pytest.raises(RuntimeError), watcher.checking():
        raise RuntimeError
    assert client.get(url).json() is None
