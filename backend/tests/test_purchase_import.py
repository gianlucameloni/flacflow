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
