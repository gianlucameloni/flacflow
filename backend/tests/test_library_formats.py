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
    assert client.get(ALBUMS).json()["total"] == 1
    assert client.get(ALBUMS, params={"preferred_format": ""}).json()["total"] == 2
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


def test_mixed_export_tree_and_partial_formats(client, settings, make_flac):
    import subprocess

    from test_library import refresh

    root = settings.export_flac
    for album in ("Both", "Partial", "Together", "Lossless"):
        for n in (1, 2):
            flac = tagged(make_flac, root / "FLAC" / album / f"{n}.flac", album=album, title=f"Song {n}",
                          TRACKNUMBER=str(n), GENRE="Rock", COMPOSER="Composer")
            if album == "Lossless" or (album == "Partial" and n == 2):
                continue
            folder = flac.parent if album == "Together" else root / "MP3" / album
            folder.mkdir(parents=True, exist_ok=True)
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(flac), "-metadata", "composer=", str(folder / f"{n}.mp3")], check=True)
    folder_id = add(client, root)

    def get(endpoint, **params):
        return client.get("/api/library/" + endpoint, params=params).json()

    def queue(**params):
        return client.post("/api/library/queue", json=params).json()["items"]

    assert get("albums")["total"] == 4
    assert get("tracks")["total"] == 8
    assert get("albums", preferred_format="")["total"] == 7
    assert get("tracks", preferred_format="")["total"] == 13
    assert get("tracks", format="MP3")["total"] == 5
    assert get("albums", format="MP3")["total"] == 3
    assert get("statistics")["tracks"] == 8 and get("statistics")["files"] == 13
    assert len(get("discovery")["recent"]) == 4
    for endpoint in ("artists/main_artist", "tags/genre", "tags/albumartist"):
        [artist] = get(endpoint, preferred_format="MP3")["items"]
        assert (artist["albums"], artist["tracks"]) == (4, 8)
    assert get("facets")["facets"]["genre"][0]["tracks"] == 8
    assert get("tags/composer", preferred_format="MP3")["items"][0]["tracks"] == 8
    assert get("artists/credit", preferred_format="MP3", value_search="Composer")["items"][0]["tracks"] == 8
    assert get("artists/main_artist", preferred_format="")["items"][0]["tracks"] == 13
    preferred = {"preferred_format": "MP3"}
    items = get("tracks", **preferred)["items"]
    assert len(items) == 8
    assert [row["id"] for row in items] == [row["id"] for row in queue(**preferred)]
    assert [get("tracks", **preferred, offset=i, limit=1)["items"][0]["id"] for i in range(8)] == [
        item["id"] for item in items]
    assert sum(row["format"].startswith("MP3") for row in items) == 5
    [both] = get("albums", q="Both")["items"]
    resume = queue(**preferred, album_ids=[both["id"]])
    assert len(resume) == 2 and all(r["format"].startswith("MP3") for r in resume)
    assert [v["codec"] for v in resume[1]["variants"]] == ["MP3", "FLAC"]
    first, second = [row for row in items if row["album"]["title"] == "Partial"]
    assert [v["codec"] for v in first["variants"]] == ["MP3", "FLAC"]
    assert second["format"].startswith("FLAC")
    [selected] = queue(**preferred, track_ids=[first["id"]])
    assert selected["id"] == first["id"]
    [album] = get("albums", **preferred, q="Partial")["items"]
    assert album["track_count"] == 2
    assert [r["id"] for r in queue(**preferred, album_ids=[album["id"]])] == [first["id"], second["id"]]
    detail = get(f"albums/{album['id']}", **preferred)["tracks"]
    assert detail[0]["playback"]["id"] == first["id"] and "playback" not in detail[1]
    old = get("tracks", preferred_format="")["items"]
    refresh(client, folder_id)
    assert [row["id"] for row in old] == [row["id"] for row in get("tracks", preferred_format="")["items"]]


def test_audio_quality_keeps_only_common_fields_per_copy(client, settings, library):
    open_ws(client)
    run_export(client, plan(client, album_ids=[album_id(client, "Night")]))
    for root in (settings.export_flac, settings.export_mp3):
        add(client, root)
    [album] = client.get(ALBUMS).json()["items"]
    flac, mp3 = [v["id"] for v in album["variants"]]
    with Session(client.app.state.engine) as session:
        tracks = session.exec(select(LibraryTrack).where(LibraryTrack.album_id == mp3)).all()
        assert len(tracks) > 1
        rate = tracks[0].sample_rate
        assert rate
        for i, track in enumerate(tracks):
            track.bitrate = 192 if i == 0 else 245
            track.bitrate_mode = "VBR"
        session.commit()
    detail = client.get(f"{ALBUMS}/{flac}").json()
    quality = detail["quality"]
    assert quality[str(flac)]["codec"] == "FLAC"
    assert quality[str(flac)]["depth"] == "16 bit"
    assert quality[str(mp3)] == {"codec": "MP3", "sample_rate": rate,
                                  "bitrate": None, "bitrate_mode": "VBR", "depth": None}
    rows = client.get("/api/library/tracks", params={"preferred_format": "MP3"}).json()["items"]
    assert {row["bitrate"] for row in rows} == {192, 245}
    assert all(row["bitrate_mode"] == "VBR" for row in rows)
    with Session(client.app.state.engine) as session:
        track = session.exec(select(LibraryTrack).where(LibraryTrack.album_id == mp3)).first()
        track.bitrate_mode = None
        track.sample_rate = None
        session.commit()
    incomplete = client.get(f"{ALBUMS}/{mp3}").json()["quality"][str(mp3)]
    assert incomplete["sample_rate"] is None and incomplete["bitrate_mode"] is None
