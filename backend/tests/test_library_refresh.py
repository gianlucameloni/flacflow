from conftest import wait_until
from test_cleanup import export, open_ws
from test_export import paths as _paths  # noqa: F401
from test_library import add, index


def test_export_updates_only_indexed_destination(client, settings, library):
    for root in (settings.export_flac, settings.export_mp3):
        root.mkdir(exist_ok=True, parents=True)
        add(client, root)
    before = client.get("/api/library/folders").json()
    open_ws(client)
    export(client, ["Night"])
    wait_until(lambda: index(client)["total"] == 1, what="automatic library refresh")
    after = client.get("/api/library/folders").json()
    assert [r for r in after if r["path"] == str(settings.export_mp3)] == [
        r for r in before if r["path"] == str(settings.export_mp3)
    ]
    assert len(after) == 2
