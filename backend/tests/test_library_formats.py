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


def test_lux_two_editions_and_two_formats(client, settings, make_flac):
    import subprocess

    from test_library import index, refresh

    from flacflow.core.subsonic_catalog import catalog

    root = settings.export_flac
    for label, count in (("Standard Edition", 15), ("Complete Works", 18)):
        for i in range(1, count + 1):
            source = tagged(make_flac, root / "flac" / label / f"{i}.flac", album="LUX", title=f"Song {i}",
                            TRACKNUMBER=str(i), ALBUMARTIST="ROSALÍA", ARTIST="ROSALÍA", LABEL="Columbia",
                            EDITION=label, DATE="2025")
            mp3 = root / "mp3" / label / f"{i}.mp3"
            mp3.parent.mkdir(exist_ok=True, parents=True)
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(source), str(mp3)], check=True)
        if count == 15:
            folder = add(client, root)
            assert index(client)["total"] == 1
        else:
            refresh(client, folder)
    assert index(client, preferred_format="")["total"] == 4
    for codec in ("FLAC", "MP3"):
        cards = index(client, q="Columbia", preferred_format=codec)["items"]
        assert sorted(c["track_count"] for c in cards) == [15, 18]
        assert all(len(c["variants"]) == 2 and c["variants"][0]["codec"] == codec for c in cards)
    stats = client.get("/api/library/statistics").json()
    assert (stats["tracks"], stats["files"]) == (33, 66)
    with Session(client.app.state.engine) as session:
        for codec in ("FLAC", "MP3"):
            result = catalog(session, settings, "getAlbumList2", {"type": "newest"}, codec)
            assert len(result["albumList2"]["album"]) == 2
    standard, complete = sorted(index(client)["items"], key=lambda a: a["track_count"])
    url = f"{ALBUMS}/{standard['id']}/editions"
    rows = {r["id"]: r for r in client.get(url).json()["items"]}
    left, right = (rows[c["id"]]["format_ids"] for c in (standard, complete))
    body = {"other": complete["id"], "formats": left, "other_formats": right}
    assert client.post(url, json={**body, "action": "edition", "other_formats": right[::-1]}).status_code == 409
    for action in ("reject", "restore", "edition"):
        assert client.post(url, json={**body, "action": action}).is_success
        assert index(client, edition_profile=1)["total"] == (1 if action == "edition" else 2)
    assert index(client)["total"] == 2
    [card] = index(client, edition_profile=1)["items"]
    assert (card["edition_count"], card["copy_count"], len(card["variants"])) == (2, 4, 2)
    rows = {r["id"]: r for r in client.get(url).json()["items"]}
    assert rows[left[0]]["edition"] == rows[left[1]]["edition"] != rows[right[0]]["edition"] == rows[right[1]]["edition"]
    [mp3] = index(client, edition_profile=1, preferred_format="MP3")["items"]
    assert mp3["formats"] == ["MP3"]
    assert client.post(url, json={"other": left[0], "action": "prefer"}).is_success
    [favorite] = index(client, edition_profile=1, preferred_format="MP3")["items"]
    assert favorite["id"] == left[0]
    queue = client.post("/api/library/queue", json={"edition_profile": 1, "preferred_format": "MP3"}).json()
    assert len(queue["items"]) == 15 and all(item["format"].startswith("FLAC") for item in queue["items"])
    for params, count in (({}, 33), ({"edition_profile": 1, "q": "Song 18"}, 18)):
        queue = client.post("/api/library/queue", json={"scope": "albums", **params}).json()
        assert len(queue["items"]) == count
    assert client.post(url, json={**body, "action": "separate"}).is_success
    assert index(client, edition_profile=1)["total"] == 2


def test_equal_length_editions_respect_mastering_and_manual_decisions(client, settings, make_flac):
    import subprocess

    from test_library import index

    root = settings.export_flac
    for label in ("Standard Edition", "Complete Works", "Tour Edition"):
        source = tagged(make_flac, root / "flac" / label / "01.flac", album="LUX", EDITION=label)
        mp3 = root / "mp3" / label / "01.mp3"
        mp3.parent.mkdir(parents=True)
        args = ["-metadata", "MASTERING=Different"] if label == "Tour Edition" else []
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(source), *args, str(mp3)], check=True)
    add(client, root)
    cards = index(client)["items"]
    assert len(cards) == 4
    assert {c["edition_tag"] for c in cards if c["variants"]} == {"Standard Edition", "Complete Works"}
    standard = next(c for c in cards if c["edition_tag"] == "Standard Edition")
    url = f"{ALBUMS}/{standard['id']}/editions"
    other = standard["variants"][1]["id"]
    for action, expected in (("reject", 5), ("restore", 4), ("edition", 5)):
        assert client.post(url, json={"other": other, "action": action}).is_success
        assert index(client)["total"] == expected
