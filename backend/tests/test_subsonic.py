import hashlib
import logging
import os
from xml.etree import ElementTree as ET

from flacflow.api.subsonic_routes import access_filter
from flacflow.core.subsonic_devices import Devices

ADMIN = "/api/subsonic"
DEVICES = ADMIN + "/devices"


def credentials(client, name="Phone", fmt="MP3"):
    response = client.post(DEVICES, json={"name": name, "format": fmt})
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    user = response.json()
    salt = "0123456789"
    token = hashlib.md5((user["password"] + salt).encode(), usedforsecurity=False).hexdigest()
    return user, {"u": user["username"], "s": salt, "t": token, "c": "test", "v": "1.16.1", "f": "json"}


def test_devices_opt_in_and_revoke(client, settings):
    assert client.get(ADMIN).json() == {"enabled": False, "devices": []}
    phone, first = credentials(client)
    _, second = credentials(client, "Desktop", "FLAC")
    url = "/rest/ping.view"
    assert client.get(url, params=first).status_code == 404
    assert client.post(DEVICES, json={"name": "  "}).status_code == 422
    assert client.post(DEVICES, json={"name": "Phone", "format": "bad"}).status_code == 422
    state = client.put(ADMIN, json={"enabled": True})
    assert "password" not in state.text and phone["password"] not in state.text
    assert all("profile_id" not in d for d in state.json()["devices"])
    assert [d["format"] for d in state.json()["devices"]] == ["MP3", "FLAC"]
    private = Devices(settings.config)
    assert private.read().find(first["u"]).accepts(first)
    if os.name == "posix":
        assert private.path.stat().st_mode & 0o077 == 0
    for params in ({"f": "json"}, first | {"p": phone["password"]}, first | {"t": "bogus"},
                   first | {"u": second["u"]}, first | {"s": ""}):
        body = client.get(url, params=params).json()["subsonic-response"]
        assert body["status"] == "failed" and body["error"]["code"] == 40
    assert client.post("/rest/ping", data=first).json()["subsonic-response"]["status"] == "ok"
    device = DEVICES + "/" + first["u"]
    updated = client.put(device, json={"name": "New", "format": "FLAC"})
    assert updated.json() == {"name": "New", "format": "FLAC", "username": first["u"]}
    assert private.read().find(first["u"]).format == "FLAC"
    assert client.get(url, params=first).json()["subsonic-response"]["status"] == "ok"
    assert client.delete(device).is_success
    assert client.get(url, params=first).json()["subsonic-response"]["error"]["code"] == 40
    assert client.get(url, params=second).json()["subsonic-response"]["status"] == "ok"
    assert client.put(ADMIN, json={"enabled": False}).is_success
    assert client.get(url, params=second).status_code == 404


def test_xml_and_invalid_store(client, settings):
    _, auth = credentials(client)
    client.put(ADMIN, json={"enabled": True})
    del auth["f"]
    xml = ET.fromstring(client.get("/rest/ping", params=auth).content)
    assert xml.tag == "{http://subsonic.org/restapi}subsonic-response" and xml.get("status") == "ok"
    xml = ET.fromstring(client.get("/rest/getUser", params=auth).content)
    assert xml[0].get("username") == auth["u"] and xml[0].get("adminRole") == "false"
    assert client.post("/rest/ping", content=b"a" * 17000).status_code == 413
    Devices(settings.config).path.write_text("{", encoding="utf-8")
    assert client.get("/rest/ping", params=auth).status_code == 503


def test_uvicorn_access_query_redaction():
    record = logging.LogRecord("uvicorn.access", 20, "", 1, "%s %s %s %s %s",
                               ("host", "GET", "/prefix/rest/ping.view?t=token", "1.1", 200), None)
    assert access_filter.filter(record)
    assert "token" not in record.getMessage() and "ping.view" in record.getMessage()


def test_authenticated_client_stream_and_browse(client, settings, make_flac):
    from test_library import add, tagged

    path = tagged(make_flac, settings.export_flac / "Music" / "01.flac", GENRE="Soundtrack")
    folder = add(client, settings.export_flac)
    _, auth = credentials(client)
    client.put(ADMIN, json={"enabled": True})
    user = client.get("/rest/getUser", params=auth).json()["subsonic-response"]["user"]
    assert user["folder"] == [folder]
    result = client.get("/rest/search3.view", params={**auth, "query": ""})
    [track] = result.json()["subsonic-response"]["searchResult3"]["song"]
    assert track["title"] == "Opening" and track["suffix"] == "flac"
    params = {**auth, "id": track["id"]}
    raw = client.get("/rest/stream.view", params={**params, "format": "raw"}, headers={"Range": "bytes=0-3"})
    assert raw.status_code == 206 and raw.content == b"fLaC"
    assert client.post("/rest/download", data=params).content == path.read_bytes()
    mp3 = client.post("/rest/stream", data={**params, "maxBitRate": "0"})
    assert mp3.headers["content-type"] == "audio/mpeg" and mp3.content[:3] == b"ID3"
    assert client.post("/rest/stream", data={**params, "format": "flac"}).content == path.read_bytes()
    assert client.get("/rest/stream", params=params | {"t": "bad"}).json()["subsonic-response"]["error"]["code"] == 40
    assert client.get("/rest/stream", params=params | {"id": "0"}).json()["subsonic-response"]["error"]["code"] == 10
    assert client.get("/rest/stream", params=params | {"id": "123456"}).json()["subsonic-response"]["error"]["code"] == 70
    xml = ET.fromstring(client.get("/rest/getGenres", params=auth | {"f": "xml"}).content)
    assert xml[0][0].text == "Soundtrack"


def test_submariner_startup_and_playback(client, settings, make_flac):
    from test_library import add, tagged

    tagged(make_flac, settings.export_flac / "Music" / "01.flac")
    add(client, settings.export_flac)
    _, auth = credentials(client)
    del auth["f"]  # Submariner parses XML.
    auth["c"] = "Submariner"
    client.put(ADMIN, json={"enabled": True})
    ns = "{http://subsonic.org/restapi}"

    def call(method, **params):
        response = client.get(f"/rest/{method}.view", params=auth | params)
        assert response.status_code == 200
        root = ET.fromstring(response.content)
        assert root.get("status") == "ok", (method, response.text)
        return root

    for profile in (None, 1):
        if profile:
            result = client.put(f"{DEVICES}/{auth['u']}", json={"name": "Mac", "profile_id": profile})
            assert result.is_success
        call("ping")
        assert call("getLicense")[0].get("valid") == "true"
        assert call("getOpenSubsonicExtensions")[0].tag == ns + "openSubsonicExtensions"
        artist = call("getArtists")[0][0][0]
        assert artist.get("name") == "Künstler"
        assert call("getPlaylists")[0].tag == ns + "playlists"
        album = call("getArtist", id=artist.attrib["id"])[0][0]
        song = call("getAlbum", id=album.attrib["id"])[0][0]
        stream = client.get("/rest/stream.view", params=auth | {"id": song.attrib["id"], "format": "raw"},
                            headers={"Range": "bytes=0-3"})
        assert stream.status_code == 206 and stream.content == b"fLaC"


def test_symfonium_identifies_server(client, settings):
    _, auth = credentials(client)
    auth.update(c="Symfonium", v="1.13.0")
    client.put(ADMIN, json={"enabled": True})
    expected = {"status": "ok", "version": "1.16.1", "type": "FlacFlow",
                "serverVersion": settings.version, "openSubsonic": True}
    url = "/rest/ping.view"
    assert client.get(url, params=auth).json()["subsonic-response"] == expected
    del auth["f"]
    xml = ET.fromstring(client.get(url, params=auth).content)
    assert xml.attrib == {**expected, "openSubsonic": "true"}


def test_public_extension_list_is_empty_and_only_available_when_enabled(client, settings):
    url = "/rest/getOpenSubsonicExtensions"
    assert client.get(url).status_code == 404
    client.put(ADMIN, json={"enabled": True})
    expected = {"status": "ok", "version": "1.16.1", "type": "FlacFlow",
                "serverVersion": settings.version, "openSubsonic": True, "openSubsonicExtensions": []}
    for path in (url, url + ".view"):
        result = client.get(path, params={"f": "json"})
        assert result.json() == {"subsonic-response": expected}
        assert "no-store" in result.headers["cache-control"]
        assert client.post(path, data={"f": "json"}).json()["subsonic-response"] == expected
        xml = ET.fromstring(client.get(path).content)
        assert len(xml) == 1 and not list(xml[0]) and not xml[0].attrib
        assert xml[0].tag == "{http://subsonic.org/restapi}openSubsonicExtensions"
    for method in ("ping", "getArtists", "getPlaylists", "stream", "getOpenSubsonicExtensionsExtra"):
        result = client.get("/rest/" + method, params={"f": "json"})
        assert result.json()["subsonic-response"]["error"]["code"] == 40
    client.put(ADMIN, json={"enabled": False})
    assert client.get(url + ".view").status_code == 404


def test_unsupported_features_are_distinct_from_authentication_failures(client):
    _, auth = credentials(client)
    client.put(ADMIN, json={"enabled": True})
    for method in ("getNowPlaying", "getPodcasts"):
        response = client.get(f"/rest/{method}.view", params=auth)
        assert response.status_code == 501
        assert response.json()["subsonic-response"]["status"] == "failed"
        assert "no-store" in response.headers["cache-control"]


def test_scan_visible_exports_only(client, settings, make_flac, monkeypatch):
    from threading import Event

    from test_library import add, done, tagged

    from flacflow.core import library

    visible = settings.export_flac / "One"
    hidden = settings.export_flac / "Two"
    visible.mkdir(parents=True)
    hidden.mkdir()
    folder = add(client, visible)
    other = add(client, hidden)
    tagged(make_flac, visible / "New" / "01.flac")
    tagged(make_flac, hidden / "Hidden" / "01.flac", title="Hidden")
    phone, auth = credentials(client)
    desktop, second = credentials(client, "Desktop")
    client.put(ADMIN, json={"enabled": True})
    for device, fid in ((phone, folder), (desktop, other)):
        assert client.put(DEVICES + "/" + device["username"], json={"name": "Player", "folder_ids": [fid]}).is_success

    started, release = Event(), Event()
    calls = []
    scan = library._scan

    def pause(root, *args):
        calls.append(root)
        started.set()
        assert release.wait(5)
        return scan(root, *args)

    monkeypatch.setattr(library, "_scan", pause)
    start, status = "/rest/startScan.view", "/rest/getScanStatus.view"

    def poll(params):
        return client.get(status, params=params).json()["subsonic-response"]["scanStatus"]

    try:
        assert client.get(start, params={"f": "json"}).json()["subsonic-response"]["error"]["code"] == 40
        client.head(start, params=auth)
        assert not poll(auth)["scanning"]
        xml = ET.fromstring(client.get(start, params=auth | {"f": "xml", "c": "Submariner"}).content)
        assert xml.get("status") == "ok" and xml[0].tag.endswith("}scanStatus")
        assert xml[0].get("scanning") == "true" and started.wait(3)
        assert client.post(start, data=auth).json()["subsonic-response"]["scanStatus"]["scanning"]
        assert poll(auth)["scanning"]
        assert poll(second) == {"scanning": False, "count": 0}
    finally:
        release.set()
    assert done(client)["status"] == "done"
    assert calls == [visible]
    assert poll(auth) == {"scanning": False, "count": 1}
    assert [s["title"] for s in client.get("/rest/search3", params=auth | {"query": ""}).json()[
        "subsonic-response"]["searchResult3"]["song"]] == ["Opening"]
    assert client.put(DEVICES + "/" + phone["username"], json={"name": "Player", "folder_ids": None}).is_success
    assert client.get(start, params=auth).json()["subsonic-response"]["scanStatus"]["scanning"]
    assert done(client)["status"] == "done"
    assert sorted(calls[1:]) == [visible, hidden]


def test_symfonium_sync_pages(client, settings, make_flac):
    from sqlmodel import Session, select
    from test_library import add, tagged

    from flacflow.db.models import LibraryTrack

    path = tagged(make_flac, settings.export_flac / "Music" / "01.flac")
    add(client, settings.export_flac)
    # Search reads the index. Populate a second page without encoding 1,004 more files.
    with Session(client.app.state.engine) as session:
        row = session.exec(select(LibraryTrack)).one().model_dump(exclude={"id"})
        session.add_all([
            LibraryTrack(**(row | {"path": str(path.with_name(f"extra{i}.flac")), "track": i}))
            for i in range(2, 1006)
        ])
        session.commit()

    _, auth = credentials(client)
    client.put(ADMIN, json={"enabled": True})
    auth.update(c="Symfonium", v="1.13.0")

    def page(offset, count=1000):
        params = dict(auth, query='""', songCount=count, songOffset=offset,
                      albumCount=0, artistCount=0, albumOffset=0, artistOffset=0)
        response = client.get("/rest/search3.view", params=params).json()["subsonic-response"]
        result = response["searchResult3"]
        assert result["artist"] == result["album"] == []
        return [song["id"] for song in result["song"]]

    first = page(0)
    assert len(first) == 1000
    assert page(0, 10000) == first
    last = page(1000)
    assert len(last) == 5 and len(set(first + last)) == 1005
    assert page(1005) == []


def test_bookmarks_discovery(client):
    _, auth = credentials(client)
    client.put(ADMIN, json={"enabled": True})
    url = "/rest/getBookmarks.view"
    assert client.get(url, params={"f": "json"}).json()["subsonic-response"]["error"]["code"] == 40
    response = client.get(url, params=auth)
    assert response.status_code == 200
    assert response.json()["subsonic-response"]["bookmarks"] == {"bookmark": []}
    xml = ET.fromstring(client.get(url, params=auth | {"f": "xml"}).content)
    assert xml[0].tag == "{http://subsonic.org/restapi}bookmarks" and not list(xml[0])
