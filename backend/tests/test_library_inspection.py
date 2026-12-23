import shutil

from test_library import add, tagged


def test_inspect_index_reports_duplicate_and_unavailable_without_changing_index(client, settings, make_flac):
    root = settings.export_flac
    source = tagged(make_flac, root / "Album" / "track.flac")
    copy = root / "Album" / "copy.flac"
    shutil.copyfile(source, copy)
    add(client, root)
    copy.unlink()
    data = client.get("/api/library/inspection").json()
    assert data["cursor"] is None and data["checked"] == 2
    rows = {item["path"]: item for item in data["items"]}
    assert rows[str(source)]["available"] and not rows[str(copy)]["available"]
    assert rows[str(source)]["duplicate"] and rows[str(source)]["duplicate"] == rows[str(copy)]["duplicate"]
    assert client.get("/api/library/folders").json()[0]["tracks"] == 2


def test_forget_missing_rechecks_paths_and_keeps_other_tracks(client, settings, make_flac):
    from conftest import hash_tree
    from test_library import index, tracks

    root = settings.export_flac
    first = tagged(make_flac, root / "Album/01.flac")
    second = tagged(make_flac, root / "Album/02.flac", TRACKNUMBER="2")
    other = tagged(make_flac, root / "Other/01.flac", album="Other")
    add(client, root)
    album = next(a for a in index(client)["items"] if a["title"] != "Other")
    one, two = [t["id"] for t in tracks(client, album["id"])]
    old = first.rename(root / "old.flac")
    second.write_bytes(b"changed")
    url = "/api/library/missing"
    body = {"scope": "tracks", "ids": [one, two]}
    preview = client.post(url, json=body).json()
    assert preview["paths"] == [str(first)] and preview["checked"] == 2
    assert len(tracks(client, album["id"])) == 2
    old.rename(first)
    confirm = {**body, "token": preview["token"]}
    assert client.post(url, json=confirm).status_code == 409
    first.unlink()
    before = hash_tree(root)
    assert client.post(url, json=confirm).json() == {"removed": 1}
    assert [t["id"] for t in tracks(client, album["id"])] == [two]
    assert client.post("/api/library/tracks/availability", json={"track_ids": [one]}).json()[str(one)] == "missing"
    assert client.post(url, json=confirm).status_code == 409
    assert hash_tree(root) == before
    other.parent.rename(root / "Moved")
    albums = {"scope": "albums", "ids": [a["id"] for a in index(client)["items"]]}
    preview = client.post(url, json=albums).json()
    assert preview["paths"] == [str(other)]
    assert client.post(url, json={**albums, "token": preview["token"]}).json() == {"removed": 1}
    [folder] = client.get("/api/library/folders").json()
    assert folder["tracks"] == folder["albums"] == 1
    assert (root / "Moved/01.flac").is_file()


def test_forget_missing_excludes_offline_roots_and_links(client, settings, make_flac):
    from test_library import index

    root = settings.export_flac / "Music"
    file = tagged(make_flac, root / "Album/01.flac")
    add(client, root)
    body = {"scope": "albums", "ids": [index(client)["items"][0]["id"]]}
    url = "/api/library/missing"
    file.unlink()
    preview = client.post(url, json=body).json()
    assert preview["paths"] == [str(file)]
    moved = root.rename(settings.export_flac / "Other")
    root.mkdir()
    assert not client.post(url, json=body).json()["paths"]
    assert client.post(url, json={**body, "token": preview["token"]}).status_code == 409
    root.rmdir()
    moved.rename(root)
    file.parent.rmdir()
    file.parent.symlink_to(settings.source, target_is_directory=True)
    assert not client.post(url, json=body).json()["paths"]
    assert index(client)["total"] == 1
