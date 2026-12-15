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
        favorite = session.get(LibrarySharedFavorite, opening)
        favorite.created_at = library_listening.now_ms() - 40 * library_listening.DAY_MS
        session.add(favorite)
        session.commit()
    assert client.put("/api/library/listening/options", json={"enabled": True, "retention_days": 90}).is_success
    assert [row["title"] for row in client.get("/api/library/listening").json()["old_favorites"]] == ["Opening"]
