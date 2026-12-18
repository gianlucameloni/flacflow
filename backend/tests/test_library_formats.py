from sqlmodel import Session, select
from test_cleanup import album_id
from test_export import open_ws, plan, run_export
from test_export import paths as _paths  # noqa: F401
from test_library import add, tagged

from flacflow.db.models import LibraryTrack

ALBUMS = "/api/library/albums"


def test_same_format_stays_separate(client, settings, make_flac):
    for root in (settings.export_flac, settings.export_mp3):
        tagged(make_flac, root / "Study" / "01.flac")
        add(client, root)
    assert client.get(ALBUMS, params={"preferred_format": "FLAC"}).json()["total"] == 2


def test_prefer_one_export_format_without_hiding_different_tracklists(client, settings, library):
    open_ws(client)
    run_export(client, plan(client, album_ids=[album_id(client, "Night")]))
    for root in (settings.export_flac, settings.export_mp3):
        add(client, root)
    assert client.get(ALBUMS).json()["total"] == 2
    [item] = client.get(ALBUMS, params={"preferred_format": "MP3"}).json()["items"]
    assert item["formats"][0].startswith("MP3")
    assert [v["codec"] for v in item["variants"]] == ["MP3", "FLAC"]
    for variant in item["variants"]:
        url = f"{ALBUMS}/{variant['id']}"
        detail = client.get(url, params={"preferred_format": "MP3"}).json()
        assert detail["album"]["variants"] == item["variants"]
        data = client.get(url + "/metadata").json(raw=True)
        assert all(data["tags"][str(track["id"])] for track in detail["tracks"])
    queue = client.post("/api/library/queue", json={"preferred_format": "FLAC"}).json()
    assert len(queue["items"]) == item["track_count"]
    assert all(t["format"].startswith("FLAC") for t in queue["items"])
    with Session(client.app.state.engine) as session:
        track = session.exec(select(LibraryTrack)).first()
        track.duration += 5
        session.commit()
    assert client.get(ALBUMS, params={"preferred_format": "MP3"}).json()["total"] == 2
