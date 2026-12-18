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


def test_keep_chosen_tags_and_recheck_preview(client, settings, make_flac):
    from mutagen.flac import FLAC

    url, body, copy = prepare(client, settings, make_flac)
    track = client.get(url).json()["left"][0]
    assert client.patch("/api/tracks/tags", json={"track_ids": [track["id"]], "ops": [
        {"op": "set", "key": "TITLE", "values": ["New"]},
        {"op": "set", "key": "GENRE", "values": ["Edited"]}]}).is_success
    body.update(comparison=client.get(url).json()["token"], operation="replace", tags=True, keep_tags=["TITLE"])
    view = client.post(url + "/add", json=body).json()
    assert "TITLE" not in view["files"][0]["keys"]
    body.update(token=view["token"], same_edition=True, confirm_replace=True, selected=[0])
    assert client.post(url + "/add", json={**body, "keep_tags": []}).status_code == 409
    assert client.post(url + "/add", json=body).is_success
    done(client)
    assert FLAC(copy)["TITLE"] == ["First"]
    assert FLAC(copy)["GENRE"] == ["Edited"]


def test_add_missing_mp3_without_transcoding(client, settings):
    import srcfmt

    root = settings.source / "Acquisti" / "New"
    dest = settings.export_mp3 / "Music"
    dest.mkdir()
    for i in [1, 2]:
        srcfmt.make_mp3(root / f"{i}.mp3", {"title": f"Part {i}", "artist": "Mira", "album": "Music", "track": str(i)})
    shutil.copyfile(root / "1.mp3", dest / "1.mp3")
    add(client, dest)
    open_ws(client)
    aid = client.get("/api/albums").json()[0]["id"]
    other = client.get("/api/library/albums").json()["items"][0]["id"]
    url = f"/api/library/matches/{aid}/{other}"
    data = client.get(url).json()
    body = dict(comparison=data["token"], pairs={str(t["id"]): t["target"] for t in data["left"]})
    plan = client.post(url + "/add", json=body).json()
    assert plan["files"][1]["status"] == "new"
    body.update(token=plan["token"], selected=[1], same_edition=True)
    response = client.post(url + "/add", json=body)
    assert response.is_success, response.text
    done(client)
    assert (dest / "2.mp3").is_file()


def test_cover_replacement_after_tags_undo_in_reverse_order(client, settings, make_flac):
    from conftest import jpeg_bytes
    from mutagen.flac import FLAC
    from test_edit_api import edit, upload

    url, body, copy = prepare(client, settings, make_flac)
    track = client.get(url).json()["left"][0]
    cover = jpeg_bytes((75, 120, 45))
    image = upload(client, cover).json()["hash"]
    assert edit(client, [{"track_id": track["id"], "ops": [{"op": "set", "key": "DATE", "values": ["2026"]}],
                          "pictures": {"action": "set_front", "hash": image}}]).is_success
    snapshots = []
    for option in ("tags", "cover"):
        payload = {**body, "comparison": client.get(url).json()["token"], "operation": "replace", option: True}
        plan = client.post(url + "/add", json=payload).json()
        payload.update(token=plan["token"], same_edition=True, confirm_replace=True, selected=[0])
        before = copy.read_bytes()
        result = client.post(url + "/add", json=payload)
        assert result.is_success, result.text
        snapshots.append(("/api/export-history/activity/" + result.json()["batch"], before))
        done(client)
    assert FLAC(copy).pictures[0].data == cover and FLAC(copy)["DATE"] == ["2026"]
    assert not client.get(snapshots[0][0]).json()["ready"]
    for undo, before in reversed(snapshots):
        preview = client.get(undo).json()
        assert preview["ready"], preview
        assert client.post(undo + "/undo", params={"token": preview["token"]}).is_success
        done(client)
        assert copy.read_bytes() == before
