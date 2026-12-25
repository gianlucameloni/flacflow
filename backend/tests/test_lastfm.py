from __future__ import annotations

import json
import urllib.parse

import pytest
from sqlmodel import Session, select
from test_library import add, tagged
from test_library_listening import HISTORY, OPTIONS, enable, indexed, report

from flacflow.core import lastfm, library_listening
from flacflow.db.models import LastfmPlay, LibraryTrack

URL = "/api/lastfm"
KEY, SECRET = "a" * 32, "b" * 32


class Fake:
    """Stands in for the Last.fm endpoint and checks every signature."""

    def __init__(self):
        self.calls, self.errors, self.user = [], [], "listener"

    def __call__(self, data, headers):
        form = dict(urllib.parse.parse_qsl(data.decode()))
        signed = {k: v for k, v in form.items() if k not in ("api_sig", "format")}
        assert form["api_sig"] == lastfm.signature(signed, SECRET)
        self.calls.append(form)
        error = self.errors.pop(0) if self.errors else None
        if isinstance(error, Exception):
            raise error
        if error:
            return json.dumps({"error": error, "message": "no"}).encode()
        return json.dumps({
            "auth.getToken": {"token": "tok"},
            "auth.getSession": {"session": {"name": self.user, "key": "session-secret"}},
            "track.scrobble": {"scrobbles": {}},
            "track.updateNowPlaying": {"nowplaying": {}},
        }[form["method"]]).encode()

    @property
    def sent(self):
        return [c for c in self.calls if c["method"] == "track.scrobble"]


@pytest.fixture
def fake(monkeypatch):
    for name in ("FLACFLOW_LASTFM_API_KEY", "FLACFLOW_LASTFM_SECRET"):
        monkeypatch.delenv(name, raising=False)
    fake = Fake()
    monkeypatch.setattr(lastfm, "_post", fake)
    # Tests drive the queue themselves.
    monkeypatch.setattr(lastfm.LastfmScrobbler, "start", lambda self: None)
    return fake


@pytest.fixture
def song(fake, client, settings, make_flac):
    root = settings.export_flac / "Music"
    tagged(make_flac, root / "01.flac")
    add(client, root)
    track_id = indexed(client)[0]["id"]
    with Session(client.app.state.engine) as session:
        track = session.get(LibraryTrack, track_id)
        track.duration = 200
        session.add(track)
        session.commit()
    return track_id


def connect(client):
    assert client.put(URL + "/credentials", json={"api_key": KEY, "secret": SECRET}).is_success
    url = client.post(URL + "/connect").json()["url"]
    assert url.startswith("https://www.last.fm/api/auth/?") and SECRET not in url
    response = client.post(URL + "/complete")
    assert response.is_success, response.text
    return response.json()


def turn_on(client):
    connect(client)
    assert client.put(URL + "/enabled", json={"enabled": True}).json()["enabled"] is True
    return client.get(OPTIONS).json()


def plays(client):
    with Session(client.app.state.engine) as session:
        return [(p.id, p.status) for p in session.exec(select(LastfmPlay))]


def flush(client):
    return client.app.state.lastfm.flush()


def test_connection_is_opt_in_and_never_returns_secrets(fake, client):
    assert client.post(URL + "/connect").status_code == 400
    assert client.put(URL + "/enabled", json={"enabled": True}).status_code == 409
    state = connect(client)
    assert state == {"api_key": "setting", "secret": "setting", "user": "listener", "enabled": False, "suggestions": False, "suggestions_review": False,
                     "error": None, "pending": 0}
    exported = client.get("/api/settings/export", params={"include_secrets": True}).text
    for secret in (KEY, SECRET, "session-secret"):
        assert secret not in exported and secret not in client.get(URL).text
        assert secret not in client.get("/api/general").text
    assert client.get(OPTIONS).json()["scrobbling"] is False


def test_unapproved_token_can_be_completed_later(fake, client):
    client.put(URL + "/credentials", json={"api_key": KEY, "secret": SECRET})
    client.post(URL + "/connect")
    fake.errors = [14]
    assert client.post(URL + "/complete").status_code == 400
    assert client.post(URL + "/complete").json()["user"] == "listener"


def test_threshold_sends_once_without_shared_history(fake, client, song):
    config = turn_on(client)
    assert config["enabled"] is False and config["scrobbling"] is True
    first = report(client, song, config, 99, 0.4)
    assert plays(client) == []
    report(client, song, config, 101, 0.5, event_id=first["id"], started_at=first["started_at"])
    assert flush(client)
    report(client, song, config, 190, 0.9, event_id=first["id"], started_at=first["started_at"])
    assert flush(client)
    assert len(fake.sent) == 1 and plays(client) == [(first["id"], "done")]
    sent = fake.sent[0]
    assert sent["artist[0]"] == "Künstler" and sent["timestamp[0]"] == str(first["started_at"] // 1000)
    assert not any("/" in v or ".flac" in v for k, v in sent.items() if "[" in k)
    assert client.get(HISTORY).json()["plays"] == 0


def test_four_minutes_are_enough_and_short_tracks_never_count(fake, client, song):
    config = turn_on(client)
    for duration, seconds, expected in ((3600, 239, 0), (3600, 240, 1), (30, 30, 1)):
        with Session(client.app.state.engine) as session:
            track = session.get(LibraryTrack, song)
            track.duration = duration
            session.add(track)
            session.commit()
        report(client, song, config, seconds)
        assert len(plays(client)) == expected


def test_history_alone_and_plays_before_consent_stay_local(fake, client, song):
    config = enable(client)
    before = library_listening.now_ms() - 60_000
    report(client, song, config, 150)
    config = turn_on(client)
    report(client, song, config, 150, started_at=before)
    assert plays(client) == [] and client.get(HISTORY).json()["plays"] == 2


def test_outage_keeps_the_queue_and_revoked_access_asks_to_reconnect(fake, client, song):
    config = turn_on(client)
    report(client, song, config, 150)
    fake.errors = [OSError("offline")]
    assert flush(client) is False
    fake.errors = [29]
    assert flush(client) is False
    fake.errors = [9]
    assert flush(client) is True
    state = client.get(URL).json()
    assert state["error"] == "reconnect" and state["pending"] == 1
    count = len(fake.sent)
    assert flush(client) and len(fake.sent) == count
    assert connect(client)["enabled"] is True  # same profile: keep the choice and the queue
    assert flush(client) and client.get(URL).json()["pending"] == 0


def test_one_refused_play_does_not_discard_the_batch(fake, client, song):
    config = turn_on(client)
    report(client, song, config, 150)
    report(client, song, config, 150)
    fake.errors = [6, 6]
    assert flush(client)
    assert len(fake.sent) == 3 and {status for _, status in plays(client)} == {"done"}


def test_turning_off_clearing_and_switching_profile_drop_waiting_plays(fake, client, song):
    config = turn_on(client)
    report(client, song, config, 150)
    client.put(URL + "/enabled", json={"enabled": False})
    assert plays(client) == []
    client.put(URL + "/enabled", json={"enabled": True})
    report(client, song, config, 150)
    assert client.delete(HISTORY).status_code == 204 and plays(client) == []
    report(client, song, client.get(OPTIONS).json(), 150)
    fake.user = "someone-else"
    assert connect(client)["enabled"] is False and plays(client) == []
    assert client.delete(URL).json()["user"] is None
    assert flush(client) and fake.sent == []


def test_environment_wins_and_changed_credentials_need_a_new_connection(fake, client, monkeypatch):
    connect(client)
    monkeypatch.setenv("FLACFLOW_LASTFM_API_KEY", "c" * 32)
    state = client.get(URL).json()
    assert state["api_key"] == "env" and state["error"] == "reconnect"
    client.put(URL + "/credentials", json={"api_key": "d" * 32})
    monkeypatch.delenv("FLACFLOW_LASTFM_API_KEY")
    assert client.get(URL).json()["error"] is None
    assert client.put(URL + "/credentials", json={"secret": "not valid!"}).status_code == 400


def announce(client, track_id, config):
    response = client.post(HISTORY + "/now-playing", json={"track_id": track_id, "generation": config["generation"]})
    thread = client.app.state.lastfm._now_thread
    if thread is not None:
        thread.join(5)
    return response.status_code


def test_now_playing_is_sent_once_without_a_play(fake, client, song):
    config = client.get(OPTIONS).json()
    assert announce(client, song, config) == 204 and fake.calls == []
    config = turn_on(client)
    fake.calls.clear()
    assert announce(client, song, config) == 204
    assert [c["method"] for c in fake.calls] == ["track.updateNowPlaying"]
    sent = fake.calls[0]
    assert sent["artist"] == "Künstler" and sent["duration"] == "200" and "timestamp" not in sent
    assert plays(client) == [] and client.get(HISTORY).json()["plays"] == 0
    assert announce(client, 999, config) == 404


def test_failed_now_playing_is_dropped_and_leaves_scrobbling_alone(fake, client, song):
    config = turn_on(client)
    for error in (OSError("offline"), 9):
        fake.errors = [error]
        assert announce(client, song, config) == 204
    count = len(fake.calls)
    report(client, song, config, 150)
    assert flush(client) and len(fake.sent) == 1 and len(fake.calls) == count + 1
    assert client.get(URL).json()["error"] is None


@pytest.mark.parametrize(("credits", "artist", "album_artist"), [
    ([("ARTIST", "RADWIMPS"), ("ALBUMARTIST", "RADWIMPS"), ("ALBUMARTIST", "Kazuma Jinnouchi")], "RADWIMPS", "RADWIMPS"),
    ([("ARTIST", "RADWIMPS"), ("ARTIST", "Kazuma Jinnouchi"), ("ALBUMARTIST", "RADWIMPS")], "RADWIMPS", "RADWIMPS"),
    # One written credit is a name chosen in the tags: never split it.
    ([("ARTIST", "Kazuma Jinnouchi, RADWIMPS"), ("ALBUMARTIST", "Kazuma Jinnouchi, RADWIMPS")],
     "Kazuma Jinnouchi, RADWIMPS", "Kazuma Jinnouchi, RADWIMPS"),
    ([("ARTIST", "RADWIMPS"), ("ARTIST", "Kazuma Jinnouchi")], "RADWIMPS", "RADWIMPS"),
])
def test_separate_artists_send_the_first_name_like_other_players(
    fake, client, settings, make_flac, credits, artist, album_artist,
):
    root = settings.export_flac / "Suzume"
    make_flac(root / "01.flac", [("TITLE", "Tamaki"), ("ALBUM", "Suzume"), ("TRACKNUMBER", "1"), *credits])
    add(client, root)
    row = indexed(client)[0]
    with Session(client.app.state.engine) as session:
        track = session.get(LibraryTrack, row["id"])
        track.duration = 200
        session.add(track)
        session.commit()
    config = turn_on(client)
    fake.calls.clear()
    announce(client, row["id"], config)
    report(client, row["id"], config, 150)
    assert flush(client)
    now, sent = fake.calls
    assert (now["artist"], now["albumArtist"]) == (artist, album_artist)
    assert (sent["artist[0]"], sent["albumArtist[0]"]) == (artist, album_artist)
    # The Library still shows every credit.
    assert row["artist"] == " · ".join(value for key, value in credits if key == "ARTIST")
