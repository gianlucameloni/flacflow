import shutil
from pathlib import Path

from test_cleanup import open_ws
from test_library import add, done, tagged


def prepare(client, settings, make_flac):
    voices = settings.source / "Acquisti" / "New purchase"
    incoming = tagged(make_flac, voices / "01.flac", title="First")
    tagged(make_flac, voices / "02.flac", title="Second", TRACKNUMBER="2")
    (voices / "booklet.pdf").write_bytes(b"PDF")
    root = settings.export_flac / "Collection"
    root.mkdir(exist_ok=True)
    copy = root / incoming.name
    shutil.copyfile(incoming, copy)
    add(client, root)
    open_ws(client)
    [aid] = client.get("/api/library/matches").json()["albums"]
    [candidate] = client.get("/api/library/matches").json()["albums"][aid]
    url = f"/api/library/matches/{aid}/{candidate['album']['id']}"
    data = client.get(url).json()
    body = dict(comparison=data["token"], pairs={str(t["id"]): t["target"] for t in data["left"]})
    return url, body, copy


def test_add_missing_files(client, settings, make_flac):
    url, body, copy = prepare(client, settings, make_flac)
    original = copy.read_bytes()
    preview = client.post(url + "/add", json=body).json()
    assert [r["status"] for r in preview["files"]] == ["paired", "new", "new"]
    body.update(selected=[1, 2], token=preview["token"])
    assert client.post(url + "/add", json=body).status_code == 409
    body.update(same_edition=True)
    result = client.post(url + "/add", json=body)
    assert result.is_success, result.text
    done(client)
    assert copy.read_bytes() == original
    assert (copy.parent / "02.flac").is_file()
    assert (copy.parent / "booklet.pdf").read_bytes() == b"PDF"
    assert client.post(url + "/add", json=body).status_code == 409
    undo = "/api/export-history/activity/" + result.json()["batch"]
    plan = client.get(undo).json()
    assert client.post(undo + "/undo", params={"token": plan["token"]}).is_success
    assert list(copy.parent.iterdir()) == [copy]


def test_added_after_preview_blocks_entire_plan(client, settings, make_flac):
    url, body, copy = prepare(client, settings, make_flac)
    preview = client.post(url + "/add", json=body).json()
    new = Path(preview["target"]) / "booklet.pdf"
    new.write_bytes(b"other")
    body.update(selected=[1, 2], token=preview["token"], same_edition=True)
    assert client.post(url + "/add", json=body).status_code == 409
    assert new.read_bytes() == b"other"
    assert not (copy.parent / "02.flac").exists()


def test_replace_tags_and_restore_bytes(client, settings, make_flac):
    from mutagen.flac import FLAC

    url, body, copy = prepare(client, settings, make_flac)
    original = copy.read_bytes()
    track = client.get(url).json()["left"][0]
    assert client.patch("/api/tracks/tags", json={"track_ids": [track["id"]], "ops": [
        {"op": "set", "key": "DATE", "values": ["2026"]}]}).is_success
    body.update(comparison=client.get(url).json()["token"], operation="replace", tags=True)
    view = client.post(url + "/add", json=body).json()
    assert "DATE" in view["files"][0]["keys"]
    body.update(token=view["token"], same_edition=True, selected=[0])
    assert client.post(url + "/add", json=body).status_code == 409
    body.update(confirm_replace=True)
    result = client.post(url + "/add", json=body)
    assert result.is_success, result.text
    done(client)
    assert FLAC(copy)["DATE"] == ["2026"]
    undo = "/api/export-history/activity/" + result.json()["batch"]
    plan = client.get(undo).json()
    assert plan["files"][0]["expires"]
    assert client.post(undo + "/undo", params={"token": plan["token"]}).is_success
    assert copy.read_bytes() == original


def test_replace_mp3_with_flac_and_restore_mp3(client, settings, make_flac):
    import srcfmt
    from mutagen.flac import FLAC

    tagged(make_flac, settings.source / "Acquisti" / "new" / "01.flac", title="First")
    old = settings.export_flac / "Music" / "01.mp3"
    srcfmt.make_mp3(old, {"title": "First", "artist": "Künstler", "album": "Études",
                          "track": "1"})
    from mutagen.id3 import ID3, TCON
    id3 = ID3(old)
    id3.add(TCON(encoding=3, text=["Personal"]))
    id3.save(old)
    original = old.read_bytes()
    add(client, old.parent)
    open_ws(client)
    aid = client.get("/api/albums").json()[0]["id"]
    other = client.get("/api/library/albums").json()["items"][0]["id"]
    url = f"/api/library/matches/{aid}/{other}"
    data = client.get(url).json()
    body = dict(comparison=data["token"], pairs={str(data["left"][0]["id"]): data["right"][0]["id"]},
                operation="replace", audio=True)
    view = client.post(url + "/add", json=body).json()
    body.update(selected=[0], token=view["token"], same_edition=True, confirm_replace=True)
    response = client.post(url + "/add", json=body)
    assert response.is_success, response.text
    done(client)
    assert not old.exists()
    assert FLAC(old.with_suffix(".flac"))["GENRE"] == ["Personal"]
    undo = "/api/export-history/activity/" + response.json()["batch"]
    plan = client.get(undo).json()
    assert client.post(undo + "/undo", params={"token": plan["token"]}).is_success
    assert old.read_bytes() == original and not old.with_suffix(".flac").exists()
