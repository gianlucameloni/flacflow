from __future__ import annotations

import subprocess
from datetime import datetime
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
    return client.get("/api/library/tracks", params={"preferred_format": ""}).json()["items"]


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
    assert all(row["source"] == "flacflow" for row in data["history"])
    assert all(row["source_format"] == "FLAC" for row in data["history"])
    assert "path" not in data["history"][0]
    assert client.post(HISTORY + "/report", json={**first, "track_id": 666}).status_code == 404

    # An edited or moved file cannot be used for a new report.
    audio.rename(root / "Moved.flac")
    assert client.post(HISTORY + "/report", json=first).status_code == 404
    assert not client.get(HISTORY).json()["history"][0]["available"]
    assert client.get(HISTORY).json()["history"][0]["source_format"] == "FLAC"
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
    short = client.get(HISTORY, params={"days": 30}).json()
    assert short["plays"] == 2
    assert short["calendar"] == result["trend"]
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
    enable(client, 0)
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
    assert all(row["source"] == "subsonic" for row in result["history"])
    # The MP3 preference on the client does not identify the delivered stream.
    assert all(row["source_format"] == "FLAC" for row in result["history"])
    assert all(row["seconds"] is None and row["coverage"] is None for row in result["history"])
    assert result["unfinished"] == []


def test_discovery_arrivals_and_listening(client, settings, make_flac, monkeypatch):
    from conftest import hash_tree
    from test_library import refresh

    from flacflow.db.models import LibraryAlbum

    root = settings.export_flac / "Music"
    tagged(make_flac, root / "old/01.flac", GENRE="Folk")
    folder = add(client, root)
    with Session(client.app.state.engine) as session:
        old = session.exec(select(LibraryAlbum)).one()
        assert old.first_indexed_at
        old.first_indexed_at = None
        session.add(old)
        session.commit()
    tagged(make_flac, root / "new/01.flac", album="New", GENRE="Folk", DATE="1998")
    before = hash_tree(root)
    refresh(client, folder)
    home = client.get("/api/library/discovery").json()
    assert len(home["recent"]) == 1
    assert home["decades"] == {"1990": ["1998"], "2010": ["2018"]}
    assert len(home["genres"][0]["ids"]) == 2
    refresh(client, folder)
    again = client.get("/api/library/discovery").json()
    assert again["recent"] == home["recent"] and again["featured"] == home["featured"]
    assert client.get(HISTORY).json()["unplayed"] == []
    config = enable(client)
    report(client, indexed(client)[0]["id"], config)
    data = client.get(HISTORY).json()
    assert data["explored"] == 1 and data["indexed"] == 2
    assert data["genres"] == [{"name": "Folk", "before": 0, "after": 1}]
    assert len(data["resume"]) == len(data["unplayed"]) == 1
    assert data["resume"][0]["id"] != data["unplayed"][0]["id"]
    future = library_listening.now_ms() + 31 * library_listening.DAY_MS
    monkeypatch.setattr(library_listening, "now_ms", lambda: future)
    assert client.get(HISTORY).json()["forgotten"] == data["resume"]
    assert hash_tree(root) == before


def test_discovery_pages_and_lossless_resolution(client, settings, make_flac):
    from flacflow.db.models import LibraryTrack

    root = settings.export_flac / "Library"
    for i in range(13):
        tagged(make_flac, root / str(i) / "01.flac", album=f"Album {i}")
    add(client, root)
    with Session(client.app.state.engine) as session:
        tracks = session.exec(select(LibraryTrack)).all()
        tracks[0].format = "FLAC 44.1 kHz/24 bit"
        tracks[1].format = "AAC"
        tracks[1].sample_rate = 96000
        expected = tracks[0].album_id
        session.commit()
    home = client.get("/api/library/discovery").json()
    assert home["hires"] == [expected]
    assert home["more"] and len(home["recent"]) == 12
    page = client.get("/api/library/discovery?offset=12").json()
    assert not page["more"] and len(page["recent"]) == 1
    assert not set(home["recent"]).intersection(page["recent"])


def test_calendar_local_midnight_and_dst(client, settings, make_flac, monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Rome")
    now = int(datetime.fromisoformat("2026-03-28T23:30:00+00:00").timestamp() * 1000)
    monkeypatch.setattr(library_listening, "now_ms", lambda: now)
    config = enable(client)
    tagged(make_flac, settings.export_flac / "Release/01.flac", title="Opening")
    add(client, settings.export_flac)
    track = indexed(client)[0]["id"]
    report(client, track, config)
    now += 2 * 3600_000
    report(client, track, config)
    result = client.get(HISTORY).json()
    assert result["timezone"] == "Europe/Rome"
    assert result["calendar"] == result["trend"]
    assert result["calendar_start"] == result["today"] == result["trend"][0]["title"] == "2026-03-29"
    assert [row["title"] for row in result["hours"]] == ["0", "3"]
    assert result["weekdays"][0]["title"] == "6"
    monkeypatch.setenv("TZ", "invalid/zone")
    utc = client.get(HISTORY).json()
    assert utc["timezone"] == "UTC"
    assert len(utc["calendar"]) == 2
    assert utc["history"] == result["history"]


def test_unlimited_history_preserves_old_plays_outside_charts(client, settings, make_flac, monkeypatch):
    now = library_listening.now_ms()
    monkeypatch.setattr(library_listening, "now_ms", lambda: now)
    root = settings.export_flac / "Music"
    tagged(make_flac, root / "01.flac", GENRE="Folk")
    add(client, root)
    track = indexed(client)[0]["id"]
    initial = client.get(OPTIONS).json()
    assert not initial["enabled"] and initial["retention_days"] == 0
    config = enable(client, 0)
    report(client, track, config)
    now += 800 * library_listening.DAY_MS
    library_listening.prune(client.app.state.engine)
    data = client.get(HISTORY, params={"days": 365}).json()
    assert len(data["history"]) == 1 and data["rediscover"]
    assert not data["plays"] and not data["calendar"] and not data["genres"]
    report(client, track, config)
    data = client.get(HISTORY).json()
    assert len(data["history"]) == 2 and len(data["calendar"]) == 1
    assert data["genres"] == [{"name": "Folk", "before": 0, "after": 1}]
    enable(client, 90)
    assert client.get(OPTIONS).json()["retention_days"] == 90
    assert len(client.get(HISTORY).json()["history"]) == 1
    enable(client, 0)
    assert len(client.get(HISTORY).json()["history"]) == 1
    for invalid in (-1, 366):
        assert client.put(OPTIONS, json={"enabled": True, "retention_days": invalid}).status_code == 422


def test_listener_isolation(client, settings, make_flac, monkeypatch):
    from flacflow.core import listening_profiles

    root = settings.export_flac / "Music"
    tagged(make_flac, root / "01.flac")
    add(client, root)
    track = indexed(client)[0]["id"]
    first = report(client, track, enable(client))
    with Session(client.app.state.engine) as session:
        second = listening_profiles.save(session, "Anna").id
        listening_profiles.make_default(session, second)
        session.commit()
    suffix = f"?profile_id={second}"
    assert client.get(OPTIONS + "?profile_id=9999").status_code == 404
    monkeypatch.setattr(library_listening.lastfm, "active", lambda _: True)
    off = client.get(OPTIONS + suffix).json()
    assert not off["enabled"] and not off["scrobbling"]
    assert client.get(OPTIONS).json()["scrobbling"]
    assert client.get(HISTORY + suffix).json()["plays"] == 0
    config = client.put(OPTIONS + suffix, json={"enabled": True, "retention_days": 0}).json()
    body = {**first, "generation": config["generation"]}
    assert client.post(HISTORY + "/report" + suffix, json=body).status_code == 409
    body["id"] = str(uuid4())
    assert client.post(HISTORY + "/report" + suffix, json=body).status_code == 204
    assert [r["id"] for r in client.get(HISTORY + suffix).json()["history"]] == [body["id"]]
    with Session(client.app.state.engine) as session:
        from flacflow.core.library import Access
        library_listening.scrobble(session, Access(settings), "phone", [(track, None)], second)
    assert client.get(HISTORY + suffix).json()["plays"] == 2
    assert client.delete(HISTORY + suffix).status_code == 204
    assert client.post(HISTORY + "/report" + suffix, json=body).status_code == 204
    assert client.get(HISTORY + suffix).json()["plays"] == 0
    assert [r["id"] for r in client.get(HISTORY).json()["history"]] == [first["id"]]


def test_existing_listens_keep_unknown_format(tmp_path):
    from alembic import command

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    engine = make_engine(tmp_path / "existing.db")
    command.upgrade(alembic_config(str(engine.url)), "0060")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO librarylisten (id, played_at, track_id, album_id, title, artist, album, album_artist, duration) "
            "VALUES ('client-old', 100, 1, 2, 'Opening', 'Artist', 'Album', 'Artist', 125)"
        )
    run_migrations(engine)
    with Session(engine) as session:
        event = session.exec(select(LibraryListen)).one()
        assert event.id == "client-old" and event.profile_id == 1 and event.title == "Opening"
        assert event.source_format is None
