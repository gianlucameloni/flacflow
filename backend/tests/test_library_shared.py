from __future__ import annotations

from sqlmodel import Session
from test_library import add, tagged
from test_subsonic import ADMIN, credentials

from flacflow.core import library_listening
from flacflow.db.models import LibrarySharedFavorite

SHARED = "/api/library/shared"


def seed(client, settings, make_flac):
    root = settings.export_flac / "Music"
    one = tagged(make_flac, root / "01.flac")
    two = tagged(make_flac, root / "02.flac", title="Closing", TRACKNUMBER="2")
    add(client, root)
    reference = settings.config.parent / "reference"
    settings.reference_roots = str(reference)
    tagged(make_flac, reference / "01.flac", title="Reference")
    add(client, reference)
    data = client.get("/api/library/tracks").json()["items"]
    return {entry["title"]: entry["id"] for entry in data}, one, two


def test_web_shared_playlists_are_ordered_and_validate_the_current_export(client, settings, make_flac):
    ids, _, closing = seed(client, settings, make_flac)
    opening, closing_id, reference = (ids[title] for title in ("Opening", "Closing", "Reference"))
    route = SHARED + "/playlists"
    assert client.get(SHARED).json() == {"playlists": [], "favorites": []}
    assert client.post(route, json={"name": "Bad", "track_ids": [opening, reference]}).status_code == 422
    assert client.post(route, json={"name": "Bad", "track_ids": [opening, 99999]}).status_code == 422
    assert client.post(route, json={"name": "Bad", "track_ids": ["/Music/01.flac"]}).status_code == 422
    response = client.post(route, json={"name": "   Night drive   ", "track_ids": [closing_id, opening, closing_id]})
    assert response.status_code == 201 and response.headers["cache-control"] == "private, no-store"
    playlist = response.json()
    assert playlist["count"] == 3 and playlist["name"] == "Night drive"
    assert client.post(route, json={"name": "Ｎｉｇｈｔ drive", "track_ids": []}).status_code == 409
    url = f"{route}/{playlist['id']}"
    data = client.get(url).json()
    assert [entry["track_id"] for entry in data["items"]] == [closing_id, opening, closing_id]
    assert "path" not in response.text and "path" not in str(data)

    # Replacing a song with a symlink invalidates it even if the cached Library row still exists.
    original = closing.with_suffix(".old")
    closing.rename(original)
    closing.symlink_to(original)
    data = client.get(url).json()
    assert [entry["item"] is None for entry in data["items"]] == [True, False, True]
    updated = client.put(url, json={"name": "Night sessions", "track_ids": [opening, closing_id], "revision": 1})
    assert updated.is_success and updated.json()["revision"] == 2
    assert client.put(url, json={"name": "Stale edit", "revision": 1}).status_code == 409
    assert client.put(url, json={"name": "Invalid", "track_ids": [opening, closing_id, closing_id], "revision": 2}).status_code == 422
    assert client.delete(url, params={"revision": 1}).status_code == 409
    assert client.delete(url, params={"revision": 2}).status_code == 204
    assert client.get(url).status_code == 404


def test_subsonic_collections_are_shared_and_expose_export_songs_only(client, settings, make_flac):
    ids, _, closing = seed(client, settings, make_flac)
    opening, closing_id, reference = (ids[title] for title in ("Opening", "Closing", "Reference"))
    _, phone = credentials(client)
    _, desktop = credentials(client, "Desktop")
    assert client.put(ADMIN, json={"enabled": True}).is_success

    def wire(method, auth, values=(), *, send="GET"):
        values = [*auth.items(), *values]
        if send == "POST":
            from urllib.parse import urlencode

            response = client.post(f"/rest/{method}.view", content=urlencode(values))
        else:
            response = client.get(f"/rest/{method}.view", params=values)
        return response.json()["subsonic-response"]

    assert wire("getPlaylists", phone, [("username", desktop["u"])])["error"]["code"] == 50
    assert wire("createPlaylist", phone, [("name", "Denied"), ("songId", reference)])["error"]["code"] == 70
    data = wire("createPlaylist", phone, [("name", "Drive"), ("songId", closing_id), ("songId", opening),
                                            ("songId", closing_id)], send="POST")
    playlist = data["playlist"]
    pid = playlist["id"]
    assert playlist["public"] and playlist["songCount"] == 3 and playlist["owner"] == phone["u"]
    assert [song["id"] for song in playlist["entry"]] == [str(closing_id), str(opening), str(closing_id)]
    assert wire("getPlaylist", desktop, [("id", pid)])["playlist"]["songCount"] == 3
    assert client.get(SHARED).json()["playlists"][0]["name"] == "Drive"
    assert wire("updatePlaylist", desktop, [("playlistId", pid), ("public", "false")])["error"]["code"] == 10

    # A missing entry is hidden on the wire. Remove index 0 of the visible list, then append.
    closing.rename(closing.with_suffix(".moved"))
    assert wire("getPlaylist", desktop, [("id", pid)])["playlist"]["songCount"] == 1
    assert wire("updatePlaylist", desktop, [("playlistId", pid), ("songIndexToRemove", 0), ("songIdToAdd", opening),
                                            ("name", "Night"), ("comment", "Shared list")])["status"] == "ok"
    web = client.get(f"{SHARED}/playlists/{pid}").json()
    assert [entry["track_id"] for entry in web["items"]] == [closing_id, closing_id, opening]
    assert web["name"] == "Night" and web["comment"] == "Shared list"
    assert wire("star", phone, [("id", opening), ("id", reference)])["error"]["code"] == 70
    assert client.get(SHARED).json()["favorites"] == []
    assert wire("star", phone, [("id", opening)])["status"] == "ok"
    [song] = wire("getStarred2", desktop)["starred2"]["song"]
    assert song["id"] == str(opening) and song["starred"] and "path" not in song
    assert wire("getSong", desktop, [("id", opening)])["song"]["starred"] == song["starred"]
    assert client.get(f"{SHARED}/favorites/{opening}").json() == {"starred": True, "available": True}
    assert client.put(f"{SHARED}/favorites/{opening}", json={"starred": False}).status_code == 204
    assert wire("getStarred", desktop)["starred"]["song"] == []
    assert wire("deletePlaylist", desktop, [("id", pid)])["status"] == "ok"
    assert client.get(SHARED).json()["playlists"] == []
    assert wire("getUser", desktop)["user"]["adminRole"] is False
    assert wire("createUser", desktop)["status"] == "failed"


def test_old_shared_favorites_in_rediscovery(client, settings, make_flac):
    ids, _, _ = seed(client, settings, make_flac)
    opening = ids["Opening"]
    assert client.put(f"{SHARED}/favorites/{opening}", json={"starred": True}).status_code == 204
    assert client.put(f"{SHARED}/favorites/{ids['Reference']}", json={"starred": True}).status_code == 422
    with Session(client.app.state.engine) as session:
        favorite = session.get(LibrarySharedFavorite, (opening, 0))
        favorite.created_at = library_listening.now_ms() - 40 * library_listening.DAY_MS
        session.add(favorite)
        session.commit()
    assert client.put("/api/library/listening/options", json={"enabled": True, "retention_days": 90}).is_success
    assert [row["title"] for row in client.get("/api/library/listening").json()["old_favorites"]] == ["Opening"]


def test_personal_collections_follow_credentials_and_reject_other_ids(client, settings, make_flac):
    from flacflow.core import listening_profiles

    ids, _, _ = seed(client, settings, make_flac)
    track = ids["Opening"]
    with Session(client.app.state.engine) as session:
        anna = listening_profiles.save(session, "Anna").id
        session.commit()
    _, phone = credentials(client)
    _, other = credentials(client, "Desktop")
    assert client.put(ADMIN, json={"enabled": True}).is_success
    url = f"{ADMIN}/devices/{phone['u']}"
    assert client.put(url, json={"name": "Phone", "profile_id": 999}).status_code == 404
    assert client.put(url, json={"name": "Phone", "profile_id": anna}).is_success
    assert client.put(url, json={"name": "Phone 2"}).json()["profile_id"] == anna

    def wire(method, auth, **params):
        return client.get(f"/rest/{method}", params=auth | params).json()["subsonic-response"]

    private = wire("createPlaylist", phone, name="Drive", songId=track)["playlist"]
    assert not private["public"]
    for scope in ("", "?profile_id=1"):
        assert client.post(SHARED + "/playlists" + scope, json={"name": "Drive", "track_ids": []}).is_success
        assert client.get(f"{SHARED}/playlists/{private['id']}" + scope).status_code == 404
    assert wire("getPlaylist", other, id=private["id"], profile_id=anna)["error"]["code"] == 70
    assert wire("deletePlaylist", other, id=private["id"])["error"]["code"] == 70
    assert wire("updatePlaylist", other, playlistId=private["id"], name="No")["error"]["code"] == 70
    assert wire("star", phone, id=track)["status"] == "ok"
    assert wire("getPlaylist", phone, id=private["id"])["playlist"]["entry"][0]["starred"]
    assert not wire("getStarred2", other)["starred2"]["song"]
    assert client.get(SHARED + f"?profile_id={anna}").json()["favorites"][0]["track_id"] == track
    assert wire("star", other, id=track)["status"] == "ok"
    assert wire("unstar", phone, id=track)["status"] == "ok"
    assert wire("getStarred2", other)["starred2"]["song"]
    assert client.delete(url).is_success
    assert wire("getPlaylists", phone)["error"]["code"] == 40
    assert client.get(SHARED + f"?profile_id={anna}").json()["playlists"][0]["name"] == "Drive"


def test_migrate_shared_collections(tmp_path):
    from alembic import command

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    engine = make_engine(tmp_path / "existing.db")
    command.upgrade(alembic_config(str(engine.url)), "0059")
    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO librarysharedplaylist VALUES (12,'Mix','mix','[1,2,1]','',10,20,3)")
        conn.exec_driver_sql("INSERT INTO librarysharedfavorite VALUES (1,10)")
    run_migrations(engine)
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT id,track_ids,revision,scope FROM librarysharedplaylist").one() == (12, "[1,2,1]", 3, 0)
        assert conn.exec_driver_sql("SELECT track_id,created_at,scope FROM librarysharedfavorite").one() == (1, 10, 0)


def test_verified_copy_keeps_collections_and_listens(client, settings, make_flac, caplog):
    import logging
    import os
    import shutil

    from test_library import add, index, refresh, tracks
    from test_library_listening import HISTORY, enable

    root = settings.export_flac / "Music"
    path = tagged(make_flac, root / "01.flac")
    folder = add(client, root)
    album = index(client)["items"][0]["id"]
    [track] = tracks(client, album)
    tid = str(track["id"])
    _, auth = credentials(client)
    client.put(ADMIN, json={"enabled": True})
    enable(client)

    def wire(method, **params):
        return client.get(f"/rest/{method}.view", params=auth | params).json()["subsonic-response"]

    pid = wire("createPlaylist", name="Drive", songId=tid)["playlist"]["id"]
    assert wire("star", id=tid)["status"] == "ok"
    assert wire("scrobble", id=tid)["status"] == "ok"
    shutil.copyfile(path, path.with_suffix(".tmp"))
    os.utime(path.with_suffix(".tmp"), (1, 1))
    path.with_suffix(".tmp").replace(path)
    assert tracks(client, album)[0]["issue"] == "changed"
    with caplog.at_level(logging.INFO):
        assert wire("scrobble", id=tid)["error"]["code"] == 70
        assert wire("scrobble", id=tid, time=1)["status"] == "ok"
        assert wire("scrobble", id=tid, submission="invalid")["error"]["code"] == 10
    messages = [r.getMessage() for r in caplog.records if "Subsonic scrobble" in r.getMessage()]
    assert len(messages) == 3 and "unavailable" in messages[0] and "before" in messages[1]
    assert all(value not in str(messages) for value in (auth["u"], auth["t"], str(path), track["title"]))
    assert refresh(client, folder)["status"] == "done"
    assert wire("scrobble", id=tid)["status"] == "ok"
    assert [s["id"] for s in wire("getStarred2")["starred2"]["song"]] == [tid]
    assert [s["id"] for s in wire("getPlaylist", id=pid)["playlist"]["entry"]] == [tid]
    history = client.get(HISTORY).json()["history"]
    assert len(history) == 2 and all(r["available"] and str(r["track_id"]) == tid for r in history)
