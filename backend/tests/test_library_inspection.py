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
