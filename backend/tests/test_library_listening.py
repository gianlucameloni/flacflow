from __future__ import annotations

import subprocess
from uuid import uuid4

from sqlmodel import Session, select
from test_library import add, tagged
from test_subsonic import ADMIN, credentials

from flacflow.core import library_listening
from flacflow.db.models import LibraryListen

HISTORY = "/api/library/listening"
OPTIONS = HISTORY + "/options"


def enable(client, days=90):
    return client.put(OPTIONS, json={"enabled": True, "retention_days": days}).json()


def indexed(client):
    return client.get("/api/library/tracks").json()["items"]


def report(client, track, config, seconds=4.5, coverage=0.4, *, event_id=None, started_at=None):
    value = {"id": event_id or str(uuid4()), "track_id": track, "generation": config["generation"],
             "started_at": library_listening.now_ms() if started_at is None else started_at,
             "seconds": seconds, "coverage": coverage}
    response = client.post(HISTORY + "/report", json=value)
    assert response.status_code == 204, response.text
    return value


def test_browser_opt_in_cumulative_reports_and_privacy(client, settings, make_flac):
    root = settings.export_flac / "Music"
    audio = tagged(make_flac, root / "01.flac")
    add(client, root)
    track_id = indexed(client)[0]["id"]
    off = client.get(OPTIONS).json()
    assert off["enabled"] is False
    report(client, track_id, off)
    assert client.get(HISTORY).json()["plays"] == 0
    config = enable(client)
    first = report(client, track_id, config)
    report(client, track_id, config, 14.5, 0.9, event_id=first["id"])
    report(client, track_id, config, 3.5, 0.2, event_id=first["id"])
    second = report(client, track_id, config, 2.5)
    response = client.get(HISTORY)
    assert response.headers["cache-control"] == "private, no-store"
    data = response.json()
    assert data["plays"] == 2 and data["seconds"] == 17.0 and data["completed"] == 1
    assert {row["id"]: row["seconds"] for row in data["history"]} == {first["id"]: 14.5, second["id"]: 2.5}
    assert data["artists"][0]["title"] == "Künstler"
    assert "path" not in data["history"][0]
    assert client.post(HISTORY + "/report", json={**first, "track_id": 666}).status_code == 404

    # An edited or moved file cannot be used for a new report.
    audio.rename(root / "Moved.flac")
    assert client.post(HISTORY + "/report", json=first).status_code == 404
    assert not client.get(HISTORY).json()["history"][0]["available"]
    assert client.delete(f"{HISTORY}/{first['id']}").status_code == 204
    assert client.post(HISTORY + "/report", json=first).status_code == 204
    assert [row["id"] for row in client.get(HISTORY).json()["history"]] == [second["id"]]
    assert client.put(OPTIONS, json={"enabled": False, "retention_days": 90}).is_success
    assert client.get(HISTORY).json()["plays"] == 1
    assert client.delete(HISTORY).status_code == 204
    assert client.get(OPTIONS).json()["started_at"] is None
    assert client.get(HISTORY).json()["history"] == []


def test_stats_group_equivalent_formats_and_show_rediscovery(client, settings, make_flac, monkeypatch):
    now = library_listening.now_ms()
    day = library_listening.DAY_MS
    monkeypatch.setattr(library_listening, "now_ms", lambda: now - 40 * day)
    config = enable(client)
    flac = settings.export_flac / "Release"
    mp3 = settings.export_mp3 / "Release"
    mp3.mkdir(parents=True)
    for position, title in enumerate(("Opening", "Closing", "Bonus"), 1):
        source = tagged(make_flac, flac / f"{position}.flac", title=title, TRACKNUMBER=str(position))
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(source), str(mp3 / f"{position}.mp3")], check=True)
    add(client, settings.export_flac)
    add(client, settings.export_mp3)
    ids = {(row["format"].split()[0], row["title"]): row["id"] for row in indexed(client)}
    report(client, ids["FLAC", "Opening"], config, 40, 0.95)
    monkeypatch.setattr(library_listening, "now_ms", lambda: now)
    report(client, ids["MP3", "Opening"], config, 10, 0.3)
    report(client, ids["MP3", "Closing"], config, 5, 0.2)
    result = client.get(HISTORY, params={"days": 90}).json()
    assert result["plays"] == 3 and result["seconds"] == 55 and result["completed"] == 1
    assert result["albums"][0]["plays"] == 3 and len(result["albums"]) == 1
    assert [(row["title"], row["plays"]) for row in result["tracks"]] == [("Opening", 2), ("Closing", 1)]
    assert [row["title"] for row in result["unheard"]] == ["Bonus"]
    assert {row["title"] for row in result["unfinished"]} == {"Opening", "Closing"}
    assert result["unfinished_albums"][0]["completed"] == 1
    assert result["unfinished_albums"][0]["total"] == 3
    assert len(result["trend"]) == 2
    assert sum(row["plays"] for row in result["hours"]) == 3
    assert sum(row["plays"] for row in result["weekdays"]) == 3
    assert client.get(HISTORY, params={"days": 30}).json()["plays"] == 2
    enable(client, 30)
    assert client.get(HISTORY, params={"days": 90}).json()["plays"] == 2
    with Session(client.app.state.engine) as session:
        assert len(session.exec(select(LibraryListen)).all()) == 2


def test_subsonic_reports_counts_with_unknown_time_and_respects_exclusions(client, settings, make_flac):
    root = settings.export_flac / "Music"
    tagged(make_flac, root / "01.flac")
    tagged(make_flac, root / "02.flac", title="Closing", TRACKNUMBER="2")
    add(client, root)
    settings.reference_roots = str(settings.config.parent / "reference")
    reference = settings.config.parent / "reference"
    tagged(make_flac, reference / "01.flac", title="Reference")
    add(client, reference)
    ids = {row["title"]: row["id"] for row in indexed(client)}
    _, phone = credentials(client)
    _, desktop = credentials(client, "Desktop")
    assert client.put(ADMIN, json={"enabled": True}).is_success

    def scrobble(auth, entries):
        response = client.get("/rest/scrobble.view", params=[*auth.items(), *entries])
        return response.json()["subsonic-response"]

    assert scrobble(phone, [("id", ids["Opening"])])["status"] == "ok"
    assert client.get(HISTORY).json()["plays"] == 0
    enable(client)
    assert scrobble(phone, [("id", ids["Opening"]), ("submission", "false")])["status"] == "ok"
    assert client.get(HISTORY).json()["plays"] == 0
    assert scrobble(phone, [("id", ids["Reference"])])["error"]["code"] == 70
    when = library_listening.now_ms()
    submissions = [("id", ids["Opening"]), ("id", ids["Closing"]), ("time", when), ("time", when)]
    assert scrobble(phone, submissions)["status"] == "ok"
    assert scrobble(phone, submissions)["status"] == "ok"
    assert client.put(HISTORY + f"/devices/{phone['u']}", json={"excluded": True}).is_success
    assert scrobble(phone, [("id", ids["Opening"])])["status"] == "ok"
    assert scrobble(desktop, [("id", ids["Opening"])])["status"] == "ok"
    result = client.get(HISTORY).json()
    assert result["plays"] == 3 and result["unknown"] == 3 and result["seconds"] == 0
    assert all(row["seconds"] is None and row["coverage"] is None for row in result["history"])
    assert result["unfinished"] == []
