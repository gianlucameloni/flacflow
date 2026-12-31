from __future__ import annotations

import shutil
import threading
from pathlib import Path

from conftest import hash_tree, jpeg_bytes, wait_until
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from test_cleanup import open_ws
from test_subsonic import ADMIN, credentials

from flacflow.core import library
from flacflow.core.export.extras import build_manifest
from flacflow.main import create_app


def done(client):
    def complete():
        value = client.get("/api/library/scan").json(raw=True)
        return value if value["status"] not in ("idle", "running") else None

    return wait_until(complete, what="library scan")


def add(client, path):
    r = client.post("/api/library/folders", json={"path": str(path)})
    assert r.status_code == 202, r.text
    result = done(client)
    assert result["status"] == "done", result
    return result["folder_id"]


def refresh(client, folder_id):
    r = client.post(f"/api/library/folders/{folder_id}/refresh")
    assert r.status_code == 202, r.text
    return done(client)


def index(client, **params):
    r = client.get("/api/library/albums", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def tracks(client, album_id):
    response = client.get(f"/api/library/albums/{album_id}")
    assert response.status_code == 200, response.text
    return response.json()["tracks"]


def tagged(make_flac, path: Path, title="Opening", album="Études", **extra):
    tags = {"ALBUM": album, "ALBUMARTIST": "Künstler", "TITLE": title, "ARTIST": "Künstler",
            "TRACKNUMBER": "1", "DATE": "2018", "LABEL": "Local Label", **extra}
    return make_flac(path, list(tags.items()))


def test_library_search_cover_playback_and_persistence_without_workspace(client, settings, make_flac):
    root = settings.export_flac / "Collection"
    album = root / "Künstler" / "Études"
    first = tagged(
        make_flac, album / "Disc 1" / "01.flac", LYRICS="Plain lyrics",
        REPLAYGAIN_TRACK_GAIN="-6.01 dB", REPLAYGAIN_TRACK_PEAK="0.9", REPLAYGAIN_ALBUM_GAIN="-3.10 dB",
    )
    tagged(make_flac, album / "Disc 2" / "01.flac", title="Second")
    (album / "cover.jpg").write_bytes(jpeg_bytes())
    first.with_suffix(".lrc").write_text("[00:02.30]Synced line\n", encoding="utf-8")
    (album / "flacflow.json").write_bytes(build_manifest(
        flacflow_version="0.0.0", exported_at="2026-01-01", provider="Qobuz", source={"path": "Purchase source"},
        profile="Standard", album={"album": "Études"}, files=[], rules=[],
    ))
    before = hash_tree(root)
    folder_id = add(client, root)
    [folder] = client.get("/api/library/folders").json()
    assert folder["available"] and folder["scanned_at"].endswith("+00:00") and folder["kind"] == "export"
    assert folder["albums"] == 1 and folder["tracks"] == 2
    for term in ("KÜNSTLER E\u0301TUDES", "Local label", "Qobuz", "Purchase source", "2018", "Collection"):
        result = index(client, q=term)
        assert result["total"] == 1 and result["items"][0]["track_count"] == 2, term
    assert index(client, q="%_")["total"] == 0
    assert index(client, folder_id=folder_id, offset=1)["items"] == []
    assert index(client, folder_id=folder_id + 1)["total"] == 0
    [result] = index(client)["items"]
    assert result["folder"] == str(album) and result["provider"] == "Qobuz"
    assert result["cover"] and result["formats"][0].startswith("FLAC ")
    rows = tracks(client, result["id"])
    assert [t["disc"] for t in rows] == [1, 2]
    track_id = rows[0]["id"]
    assert rows[0]["size"] == first.stat().st_size and rows[0]["sample_rate"] == 44100
    audio = client.get(f"/api/library/tracks/{track_id}/audio", headers={"Range": "bytes=0-3"})
    assert audio.status_code == 206 and audio.content == b"fLaC"
    window = client.get(f"/api/library/tracks/{track_id}/audio?window_start=0&window_rate=48000")
    assert window.status_code == 200 and window.content.startswith(b"RIFF")
    cover = client.get(f"/api/library/albums/{result['id']}/cover")
    assert cover.status_code == 200 and cover.headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/library/tracks/{track_id}/lyrics").json() == {
        "lyrics": "Plain lyrics", "synced_lyrics": "[00:02.30]Synced line",
    }
    assert client.get(f"/api/library/tracks/{track_id}/replaygain").json() == {
        "REPLAYGAIN_TRACK_GAIN": ["-6.01 dB"], "REPLAYGAIN_TRACK_PEAK": ["0.9"],
        "REPLAYGAIN_ALBUM_GAIN": ["-3.10 dB"],
    }
    assert client.get("/api/library/matches").json() == {"workspace_id": None, "albums": {}}
    assert hash_tree(root) == before
    with TestClient(create_app(settings)) as new:
        assert [x["id"] for x in index(new)["items"]] == [result["id"]]
        assert [t["id"] for t in tracks(new, result["id"])] == [t["id"] for t in rows]


def test_library_refresh_reuses_unchanged_ids_and_retires_changed_or_removed_files(client, settings, make_flac, monkeypatch):
    root = settings.export_flac / "Library"
    first = tagged(make_flac, root / "01.flac")
    folder_id = add(client, root)
    [album] = index(client)["items"]
    [old] = tracks(client, album["id"])
    real_read = library.read_track
    reads = []

    def record(*args):
        reads.append(args[0])
        return real_read(*args)

    monkeypatch.setattr(library, "read_track", record)
    assert refresh(client, folder_id)["status"] == "done"
    assert reads == [] and tracks(client, album["id"])[0]["id"] == old["id"]
    changed = FLAC(first)
    changed["TITLE"] = ["Updated"]
    changed.save()
    assert client.get(f"/api/library/tracks/{old['id']}/audio").status_code == 404
    assert index(client)["items"][0]["available"] is False
    assert refresh(client, folder_id)["status"] == "done" and reads == [first]
    [updated] = tracks(client, album["id"])
    assert updated["id"] != old["id"] and updated["title"] == "Updated"
    snapshot = hash_tree(root)
    assert client.delete(f"/api/library/folders/{folder_id}").status_code == 204
    assert index(client)["total"] == 0 and hash_tree(root) == snapshot
    add(client, root)
    assert client.get(f"/api/library/tracks/{updated['id']}/audio").status_code == 404


def test_library_roots_and_symlinks_are_checked_for_each_read(client, settings, make_flac):
    root = settings.export_flac / "Index"
    target = tagged(make_flac, settings.source / "private.flac")
    path = tagged(make_flac, root / "01.flac")
    (root / "02.flac").symlink_to(target)
    root_alias = settings.export_flac / "External"
    root_alias.symlink_to(settings.source, target_is_directory=True)
    assert client.post("/api/library/folders", json={"path": str(settings.source)}).status_code == 400
    assert client.post("/api/library/folders", json={"path": str(root_alias)}).status_code == 400
    folder_id = add(client, root)
    assert client.post("/api/library/folders", json={"path": str(settings.export_flac)}).status_code == 409
    [album] = index(client)["items"]
    [track] = tracks(client, album["id"])
    path.unlink()
    path.symlink_to(target)
    assert client.get(f"/api/library/tracks/{track['id']}/audio").status_code == 404
    assert client.get(f"/api/library/tracks/{track['id']}/lyrics").status_code == 404
    assert client.get(f"/api/library/tracks/{track['id']}/replaygain").status_code == 404
    assert refresh(client, folder_id)["status"] == "done" and index(client)["total"] == 0


def test_read_only_reference_root_and_revoked_permission(settings, make_flac, tmp_path):
    root = tmp_path / "Reference"
    tagged(make_flac, root / "Album" / "01.flac")
    settings.reference_roots = str(root)
    with TestClient(create_app(settings)) as client:
        add(client, root)
        [album] = index(client)["items"]
        [track] = tracks(client, album["id"])
        assert album["kind"] == "reference" and track["available"] is True
        before = hash_tree(root)
        settings.reference_roots = ""
        assert index(client)["items"][0]["available"] is False
        assert client.get(f"/api/library/tracks/{track['id']}/audio").status_code == 404
        assert hash_tree(root) == before


def test_refresh_honors_the_current_disc_folder_setting(client, settings, make_flac):
    root = settings.export_flac / "Multi-disc"
    tagged(make_flac, root / "CD1" / "01.flac")
    tagged(make_flac, root / "CD2" / "01.flac")
    folder_id = add(client, root)
    [album] = index(client)["items"]
    before = {t["id"]: t["disc"] for t in tracks(client, album["id"])}
    assert sorted(before.values()) == [1, 2]
    r = client.put("/api/settings/general", json={"disc_regex": r"^Disc (?P<disc>d+)$"})
    assert r.status_code == 200, r.text
    assert refresh(client, folder_id)["status"] == "done"
    albums = index(client)["items"]
    assert len(albums) == 2
    after = {t["id"]: t["disc"] for a in albums for t in tracks(client, a["id"])}
    assert after == dict.fromkeys(before)


def test_folder_artist_counts_include_shared_artists_once_in_total(client, settings, make_flac):
    root = settings.export_flac
    tagged(make_flac, root / "One/01.flac")
    tagged(make_flac, root / "One/02.flac", TRACKNUMBER="2")
    tagged(make_flac, root / "Two/01.flac")
    tagged(make_flac, root / "Two/Other/01.flac", ARTIST="Other", ALBUMARTIST="Other")
    one = add(client, root / "One")
    two = add(client, root / "Two")
    url = "/api/library/folders/artists"
    assert client.get(url).json() == {"total": 2, "folders": {str(one): 1, str(two): 2}}
    assert client.delete(f"/api/library/folders/{two}").status_code == 204
    assert client.get(url).json() == {"total": 1, "folders": {str(one): 1}}


def test_library_scan_cancellation_preserves_completed_index(client, settings, make_flac, monkeypatch):
    root = settings.export_flac / "Index"
    tagged(make_flac, root / "01.flac")
    folder_id = add(client, root)
    before = index(client)
    entered = threading.Event()
    original = library._scan

    def block(*args):
        cancel = args[-2]
        entered.set()
        assert cancel.wait(10)
        return original(*args)

    monkeypatch.setattr(library, "_scan", block)
    previous = client.get("/api/library/scan").json()["scan_id"]
    started = client.post(f"/api/library/folders/{folder_id}/refresh")
    assert started.status_code == 202
    assert started.json()["scan_id"] and started.json()["scan_id"] != previous
    assert entered.wait(5)
    assert client.delete(f"/api/library/folders/{folder_id}").status_code == 409
    assert client.post("/api/library/scan/cancel").status_code == 200
    assert done(client)["status"] == "cancelled" and index(client) == before
    assert client.get("/api/library/scan").json()["scan_id"] == started.json()["scan_id"]
    shutil.move(root, settings.export_flac / "Offline")
    assert client.post(f"/api/library/folders/{folder_id}/refresh").status_code == 404
    assert index(client)["items"][0]["available"] is False


def test_library_matches_exact_audio_and_partial_copies(client, settings, make_flac):
    voices = settings.source / "Acquisti" / "New purchase"
    incoming = tagged(make_flac, voices / "01.flac", title="First")
    tagged(make_flac, voices / "02.flac", title="Second", TRACKNUMBER="2")
    root = settings.export_flac / "Collection"
    for subfolder, files in (("Full", [incoming, voices / "02.flac"]), ("Partial", [incoming])):
        destination = root / subfolder
        destination.mkdir(parents=True)
        for path in files:
            shutil.copyfile(path, destination / path.name)
    metadata = root / "Different Format" / "01.flac"
    tagged(make_flac, metadata, title="First")
    audio = FLAC(metadata)
    audio.info.sample_rate = 48000  # same audio MD5, different technical format
    audio.save()
    add(client, root)
    open_ws(client)
    ws = client.get("/api/workspace").json()
    response = client.get("/api/library/matches").json()
    assert response["workspace_id"] == ws["id"]
    [matches] = response["albums"].values()
    found = {Path(x["album"]["folder"]).name: x for x in matches}
    assert found["Full"]["kind"] == "audio" and not found["Full"]["partial"] and found["Full"]["matched_tracks"] == 2
    assert found["Partial"]["kind"] == "audio" and found["Partial"]["partial"] and found["Partial"]["matched_tracks"] == 1
    assert found["Different Format"]["different_resolution"]
    assert found["Different Format"]["kind"] == "metadata" and found["Different Format"]["partial"]
    assert client.delete("/api/workspace").status_code == 204
    assert index(client)["total"] == 3


def test_library_track_search_filters_and_queues_use_the_same_matching_tracks(client, settings, make_flac):
    root = settings.export_flac / "Collection"
    folder = root / "Édition"
    first = make_flac(folder / "01.flac", [
        ("ALBUM", "Konzert"), ("ALBUM_ORIGINAL", "演奏会"), ("ALBUMARTIST", "Björk"),
        ("TITLE", "Opening (feat. Guest One)"), ("TITLE_ORIGINAL", "はじまり"), ("TITLE_INTL", "Overture"),
        ("ARTIST", "Björk"), ("ARTISTS", "Björk"), ("ARTISTS", "Duo, Inc."),
        ("TRACKNUMBER", "1"), ("DATE", "2018-03-10"), ("LABEL", "Independent Label"),
        ("GENRE", "Jazz, Rock"), ("GENRE", "Classical"), ("SOURCE", "Bandcamp"),
    ])
    make_flac(folder / "02.flac", [
        ("ALBUM", "Konzert"), ("ALBUMARTIST", "Björk"), ("ARTIST", "Björk"),
        ("TITLE", "Main Theme"), ("TRACKNUMBER", "2"), ("GENRE", "Jazz"),
        ("DATE", "2019"), ("LABEL", "Independent Label"),
    ], cover=jpeg_bytes())
    make_flac(root / "Elsewhere" / "01.flac", [("ALBUM", "Another Album"), ("ARTIST", "Other Artist")])
    folder_id = add(client, root)
    before = hash_tree(root)

    for q in ["演奏会 はじまり", "KONZERT overture", "BJO\u0308RK Guest One", "Duo, Inc."]:
        [album] = index(client, q=q)["items"]
        assert album["track_count"] == 2 and album["matched_tracks"] == 1
        response = client.get(f"/api/library/albums/{album['id']}", params={"q": q})
        assert [row["matched"] for row in response.json()["tracks"]] == [True, False]

    params = [
        ("genre", "Classical"), ("genre", "Ambient"), ("artist", "Björk"),
        ("year", "2018"), ("label", "Independent Label"), ("format", "FLAC"),
        ("resolution", "44.1 kHz/16 bit"), ("source", "Bandcamp"), ("folder_id", str(folder_id)),
    ]
    listed = client.get("/api/library/tracks", params=params).json()
    assert listed["total"] == 1
    [matched] = listed["items"]
    assert matched["tags"]["GENRE"] == ["Jazz, Rock", "Classical"]
    assert client.get("/api/library/tracks", params={"genre": "Rock"}).json()["total"] == 0
    assert client.get("/api/library/tracks", params={"q": "opening", "genre": "jazz"}).json()["total"] == 0
    assert client.get("/api/library/tracks", params={"missing": ["art", "title"]}).json()["total"] == 1
    assert client.get("/api/library/tracks", params={"missing": "genre"}).json()["total"] == 1
    facets = client.get("/api/library/facets").json()["facets"]
    assert {row["value"] for row in facets["genre"]} == {"Jazz, Rock", "Classical", "Jazz"}

    album_id = matched["album"]["id"]
    for scope, titles in [
        ("matches", ["Opening (feat. Guest One)"]),
        ("albums", ["Opening (feat. Guest One)", "Main Theme"]),
    ]:
        result = client.post("/api/library/queue", json={"genre": ["Classical"], "album_ids": [album_id], "scope": scope})
        assert result.status_code == 200 and result.json()["unavailable"] == 0
        assert [row["title"] for row in result.json()["items"]] == titles
    assert client.post("/api/library/queue", json={"track_ids": [matched["id"]]}).json()["items"][0]["id"] == matched["id"]
    assert client.get("/api/library/tracks", params={"limit": 1, "offset": 1}).json()["total"] == 3
    assert len(client.post("/api/library/queue", json={}).json()["items"]) == 3
    assert hash_tree(root) == before
    first.unlink()
    assert client.post("/api/library/queue", json={"genre": ["classical"]}).json() == {"items": [], "unavailable": 1}


def test_library_browses_explicit_artist_roles_tag_paths_and_physical_folders(client, settings, make_flac):
    root = settings.export_flac / "Browse"
    album = root / "Classical_100%" / "Recital"
    make_flac(album / "CD1" / "01.flac", [
        ("ALBUM", "Recital"), ("ALBUMARTIST", "Orchestra, Inc."), ("ARTIST", "Alice & Bob"),
        ("ARTISTS", "Alice"), ("ARTISTS", "Bob"), ("TITLE", "Adagio (feat. Duo, Inc.)"),
        ("GENRE", "Classical"), ("GENRE", "Jazz, Rock"), ("DATE", "2024-06"),
        ("COMPOSER", "Bach, J. S."), ("COMPOSER", "Anonymous"), ("WORK", "Partita: I"),
        ("PERFORMER", "Soloist, A."), ("PERFORMER", "Ensemble antica"),
    ])
    make_flac(album / "CD2" / "01.flac", [
        ("ALBUM", "Recital"), ("ALBUMARTIST", "Orchestra, Inc."), ("ARTIST", "Alice"),
        ("TITLE", "Andante"), ("GENRE", "Classical"), ("DATE", "2023"),
        ("COMPOSER", "Bach, J. S."), ("WORK", "Partita: II"), ("PERFORMER", "Another soloist"),
    ])
    make_flac(root / "ClassicalX100X" / "01.flac", [
        ("ALBUM", "Elsewhere"), ("ARTIST", "Duo, Inc."), ("TITLE", "Guest in another album"),
    ])
    folder_id = add(client, root)
    before = hash_tree(root)

    def options(endpoint, **params):
        response = client.get(f"/api/library/{endpoint}", params=params)
        assert response.status_code == 200, response.text
        return {row["value"]: row["tracks"] for row in response.json()["items"]}

    assert options("artists/main_artist") == {"Alice": 2, "Bob": 1, "Duo, Inc.": 1, "Orchestra, Inc.": 2}
    assert options("artists/guest_artist") == {"Duo, Inc.": 1}
    assert options("artists/main_artist", q="adagio", value_search="bob") == {"Bob": 1}
    assert options("tags/genre") == {"Classical": 2, "Jazz, Rock": 1}
    assert options("tags/albumartist", drill=["genre:classical"]) == {"Orchestra, Inc.": 2}
    assert options("tags/year", drill=["genre:classical", "albumartist:orchestra, inc."]) == {"2023": 1, "2024": 1}
    assert options("tags/composer") == {"Anonymous": 1, "Bach, J. S.": 2}
    assert options("tags/work", drill=["composer:bach, j. s."], year=["2024"]) == {"Partita: I": 1}
    assert options("tags/performer", drill=["composer:bach, j. s.", "work:partita: i"]) == {
        "Ensemble antica": 1, "Soloist, A.": 1,
    }
    assert client.get("/api/library/tracks", params={"drill": "invalid:value"}).status_code == 422

    def dirs(**params):
        response = client.get("/api/library/directories", params=params)
        assert response.status_code == 200, response.text
        return {row["name"]: row["tracks"] for row in response.json()["items"]}

    assert dirs() == {str(root): 3}
    assert dirs(folder_id=folder_id) == {"Classical_100%": 2, "ClassicalX100X": 1}
    assert dirs(folder_id=folder_id, directory=str(album)) == {"CD1": 1, "CD2": 1}
    assert dirs(folder_id=folder_id, directory=str(album), q="partita", year=["2024"]) == {"CD1": 1}
    assert dirs(folder_id=folder_id, directory=str(root.parent)) == {}
    params = {"directory": str(album / "CD1"), "drill": ["guest_artist:duo, inc."], "genre": ["Classical"]}
    [result] = index(client, **params)["items"]
    assert result["matched_tracks"] == 1 and result["track_count"] == 2
    assert len(client.post("/api/library/queue", json=params).json()["items"]) == 1
    assert hash_tree(root) == before


def test_library_legacy_metadata_remains_searchable_and_refresh_backfills(client, settings, make_flac):
    from alembic import command

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    root = settings.export_flac / "Legacy"
    file = tagged(make_flac, root / "01.flac", TITLE_ORIGINAL="序曲", GENRE="Modern Classical")
    folder_id = add(client, root)
    [album] = index(client)["items"]
    [track] = tracks(client, album["id"])
    initial = hash_tree(root)

    engine = make_engine(settings.db_path)
    try:
        cfg = alembic_config(engine.url.render_as_string(hide_password=False))
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.downgrade(cfg, "0037")
        run_migrations(engine)
    finally:
        engine.dispose()

    assert index(client, q="opening", artist=["Künstler"], year=["2018"])["total"] == 1
    assert client.get("/api/library/facets").json()["legacy_tracks"] == 1
    assert index(client, q="序曲")["total"] == 0
    assert refresh(client, folder_id)["status"] == "done"
    assert client.get("/api/library/facets").json()["legacy_tracks"] == 0
    assert index(client, q="序曲", genre=["Modern Classical"])["items"][0]["id"] == album["id"]
    [refreshed] = tracks(client, album["id"])
    assert refreshed["id"] == track["id"] and refreshed["path"] == str(file)
    assert hash_tree(root) == initial


def test_refresh_reuses_facets_but_reindexes_changed_artwork(client, settings, make_flac, monkeypatch):
    root = settings.export_flac / "Collection"
    tagged(make_flac, root / "Album" / "01.flac")
    folder_id = add(client, root)
    indexed = []
    original = library.browse_values

    def count(track, album, kind):
        indexed.append(track["path"])
        return original(track, album, kind)

    monkeypatch.setattr(library, "browse_values", count)
    assert refresh(client, folder_id)["status"] == "done"
    assert indexed == []
    (root / "Album" / "cover.jpg").write_bytes(jpeg_bytes())
    assert refresh(client, folder_id)["status"] == "done"
    assert len(indexed) == 1


def test_genre_spellings_count_distinct_indexed_albums(client, settings, make_flac):
    root = settings.export_flac / "Collection"
    for folder, genre in (("A", "Hip-Hop"), ("B", "Hip-Hop"), ("C", "hip-hop")):
        tagged(make_flac, root / folder / "1.flac", album=folder, GENRE=genre)
        tagged(make_flac, root / folder / "2.flac", album=folder, GENRE=genre)
    folder_id = add(client, root)
    assert client.get("/api/library/genres").json() == [{"value": "Hip-Hop", "albums": 2}, {"value": "hip-hop", "albums": 1}]
    assert client.delete(f"/api/library/folders/{folder_id}").status_code == 204
    assert client.get("/api/library/genres").json() == []


def test_compare_purchase_and_invalidate_saved_choice(client, settings, make_flac):
    voices = settings.source / "Acquisti" / "New purchase"
    incoming = tagged(make_flac, voices / "01.flac", title="First")
    tagged(make_flac, voices / "02.flac", title="Second", TRACKNUMBER="2")
    root = settings.export_flac / "Collection"
    root.mkdir(exist_ok=True)
    copy = root / incoming.name
    shutil.copyfile(incoming, copy)
    (root / "Booklet.pdf").write_bytes(b"pdf")
    add(client, root)
    open_ws(client)
    [aid] = client.get("/api/library/matches").json()["albums"]
    [candidate] = client.get("/api/library/matches").json()["albums"][aid]
    url = f"/api/library/matches/{aid}/{candidate['album']['id']}"
    data = client.get(url).json()
    assert data["available"] and "Booklet.pdf" in data["existing"]
    assert [t["reason"] for t in data["left"]] == ["audio", "unmatched"]
    payload = dict(token=data["token"], action="both", suffix="Edition",
                   pairs={str(t["id"]): t["target"] for t in data["left"]})
    assert client.post(url, json=payload).is_success
    assert client.get("/api/albums").json()[0]["purchase_choice"]["suffix"] == "Edition"
    copy.unlink()
    assert not client.get(url).json()["available"]
    assert client.post(url, json=payload).status_code == 409
    album = client.get("/api/albums").json()[0]
    assert album["purchase_choice"] is None and album["stale_purchase"] == data["token"]
    discard = f"/api/library/discard-choice/{aid}"
    assert client.post(discard, json={"action": "clear", "token": "old"}).status_code == 409
    assert client.post(discard, json={"action": "clear", "token": data["token"]}).is_success
    assert not client.get("/api/albums").json()[0]["stale_purchase"]


def test_album_metadata_reads_full_values_on_demand_and_skips_changed_files(client, settings, make_flac):
    root = settings.export_flac / "Collection"
    audio = tagged(make_flac, root / "Album" / "01.flac", MY_RATING="5", LYRICS="line " * 220)
    file = FLAC(audio)
    file["ARTISTS"] = ["Earth, Wind & Fire", "Guest"]
    file.save()
    (audio.parent / "Booklet.pdf").write_bytes(b"demo")
    (audio.parent / "outside.txt").symlink_to(audio)
    add(client, root)
    album = index(client)["items"][0]
    track = tracks(client, album["id"])[0]
    assert "LYRICS" not in track["tags"]
    url = f"/api/library/albums/{album['id']}/metadata"
    before = audio.read_bytes()
    data = client.get(url).json(raw=True)
    tags = {k.upper(): v for k, v in data["tags"][str(track["id"])].items()}
    policy = data["policy"]
    groups = policy["groups"]
    assert "CHOIR" in groups["artistic"] and "PRODUCER" in groups["technical"]
    assert "CHOIR" in policy["credits"] and "TITLE" in policy["required"]
    assert "TITLE_ORIGINAL" in groups["trackTags"] and "EDITION" in groups["albumTags"]
    assert {"UPC", "ISRC", "QOBUZ_ALBUM_ID"} <= set(groups["identifiers"])
    keys = [key for group in groups.values() for key in group]
    assert len(keys) == len(set(keys))
    assert tags["MY_RATING"] == ["5"] and len(tags["LYRICS"][0]) > 500
    assert tags["ARTISTS"] == ["Earth, Wind & Fire", "Guest"]
    assert data["extras"] == [{"path": str(audio.parent / "Booklet.pdf"), "size": 4}]
    assert audio.read_bytes() == before
    schema = {"required": ["CHOIR"], "recommended": ["MY_RATING"], "album": ["MY_RATING"]}
    assert client.put("/api/settings/general", json={"tag_schema": schema}).status_code == 200
    updated = client.get(url).json(raw=True)
    assert updated["album_fields"] == ["MY_RATING"]
    assert updated["policy"]["required"] == ["CHOIR"]
    assert updated["policy"]["recommended"] == ["MY_RATING"]
    assert updated["policy"]["groups"] == groups
    audio.write_bytes(before + b"changed")
    assert client.get(url).json(raw=True)["tags"][str(track["id"])] is None


def test_multi_artist_upgrade_keeps_ids_and_search_without_reading_audio(client, settings, make_flac):
    from alembic import command

    from flacflow.db.session import alembic_config, run_migrations

    root = settings.export_mp3 / "Credits"
    file = tagged(make_flac, root / "01.flac")
    audio = FLAC(file)
    audio["ALBUMARTIST"] = ["Alan Sparhawk", "Trampled by Turtles"]
    audio["ARTIST"] = ["AC/DC", "Duo, Inc."]
    audio.save()
    add(client, root)
    [album] = index(client)["items"]
    [track] = tracks(client, album["id"])
    assert album["artist"] == "Alan Sparhawk · Trampled by Turtles"
    assert track["artist"] == "AC/DC · Duo, Inc."
    file.rename(root / "offline.flac")
    engine = client.app.state.engine
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0054")
        conn.exec_driver_sql("UPDATE libraryalbum SET artist = 'Alan Sparhawk'")
        conn.exec_driver_sql("UPDATE librarytrack SET artist = 'AC/DC'")
    run_migrations(engine)
    [restored] = index(client, q="Trampled by Turtles")["items"]
    assert (restored["id"], restored["artist"]) == (album["id"], album["artist"])
    [restored_track] = tracks(client, album["id"])
    assert (restored_track["id"], restored_track["artist"]) == (track["id"], track["artist"])


def test_text_search_counts_out_of_range_pages_and_literal_wildcards(client, settings, make_flac):
    for i in range(3):
        tagged(make_flac, settings.export_flac / str(i) / "01.flac", title="100%_Jazz", album=f"Été {i}")
    add(client, settings.export_flac)
    for endpoint in ("tracks", "albums"):
        for offset, length in ((1, 1), (3, 0)):
            params = {"q": "ÉTÉ %_jazz", "offset": offset, "limit": 1}
            result = client.get(f"/api/library/{endpoint}", params=params).json()
            assert result["total"] == 3 and len(result["items"]) == length
        assert client.get(f"/api/library/{endpoint}", params={"q": "%_missing"}).json()["total"] == 0


def test_discography_orders_by_year_before_pagination(client, settings, make_flac):
    root = settings.export_flac / "Discography"
    for title, year in (("Alpha", "2018"), ("Bravo", "2007-03-04"), ("Charlie", "")):
        tagged(make_flac, root / title / "01.flac", album=title, DATE=year)
    add(client, root)
    assert [a["title"] for a in index(client)["items"]] == ["Alpha", "Bravo", "Charlie"]
    items = [index(client, drill=["main_artist:künstler"], limit=1, offset=i)["items"][0] for i in range(3)]
    assert [(a["title"], a["year"]) for a in items] == [("Bravo", "2007"), ("Alpha", "2018"), ("Charlie", None)]


def test_refresh_checks_remounted_content_and_preserves_index(client, settings, make_flac):
    root = settings.export_flac / "Music"
    path = tagged(make_flac, root / "01.flac")
    folder = add(client, root)
    album = index(client)["items"][0]["id"]
    [track] = tracks(client, album)
    old = root.rename(root.with_name("Original"))
    assert tracks(client, album)[0]["issue"] == "offline"
    root.mkdir()
    assert tracks(client, album)[0]["issue"] == "rootChanged"
    tagged(make_flac, path, title="Replacement")
    _, auth = credentials(client, fmt="FLAC")
    client.put(ADMIN, json={"enabled": True})
    response = client.get("/rest/stream.view", params=auth | {"id": track["id"]})
    assert response.json()["subsonic-response"]["status"] == "failed"
    assert refresh(client, folder)["status"] == "error"
    assert tracks(client, album)[0]["id"] == track["id"]
    shutil.copy2(old / path.name, path)
    assert refresh(client, folder)["status"] == "done"
    assert tracks(client, album) == [track]
    path.unlink()
    assert tracks(client, album)[0]["issue"] == "missing"


def test_digest_backfill_and_read_failure(client, settings, make_flac, monkeypatch):
    from sqlmodel import Session

    from flacflow.db.models import LibraryTrack

    root = settings.export_flac / "Music"
    path = tagged(make_flac, root / "01.flac")
    folder = add(client, root)
    album = index(client)["items"][0]["id"]
    [track] = tracks(client, album)
    with Session(client.app.state.engine) as session:
        session.get(LibraryTrack, track["id"]).content_sha256 = None
        session.commit()
    assert refresh(client, folder)["status"] == "done"
    assert tracks(client, album) == [track]

    def unreadable(*args):
        raise OSError("read error")

    with monkeypatch.context() as patch:
        patch.setattr(library, "_content_digest", unreadable)
        assert refresh(client, folder)["status"] == "done"
        shutil.copy2(path, path.with_suffix(".tmp")).replace(path)
        assert refresh(client, folder)["status"] == "error"
        assert tracks(client, album)[0]["id"] == track["id"]
    assert refresh(client, folder)["status"] == "done"
    assert tracks(client, album) == [track]


def test_changed_parent_keeps_verifiable_legacy_tracks_during_export(client, settings, make_flac, monkeypatch):
    from sqlmodel import Session

    from flacflow.db.models import LibraryTrack

    root = settings.export_flac
    path = tagged(make_flac, root / "Album" / "01.flac")
    folder = add(client, root)
    album = index(client)["items"][0]["id"]
    [track] = tracks(client, album)
    with Session(client.app.state.engine) as session:
        session.get(LibraryTrack, track["id"]).content_sha256 = None
        session.commit()
    _, auth = credentials(client, fmt="FLAC")
    client.put(ADMIN, json={"enabled": True})
    old = root.rename(root.with_name("Original"))
    root.mkdir()
    (old / "Album").rename(root / "Album")
    tagged(make_flac, root / "Other" / "02.flac", album="Other")
    entered, finish = threading.Event(), threading.Event()
    scan = library._scan

    def pause(*args):
        entered.set()
        assert finish.wait(10)
        return scan(*args)

    monkeypatch.setattr(library, "_scan", pause)
    client.app.state.library.after_export({"flac": [str(root / "Other")]})
    try:
        assert entered.wait(5)
        assert tracks(client, album) == [track]
        assert client.get(f"/api/library/tracks/{track['id']}/audio").content == path.read_bytes()
        sync = client.get("/rest/search3.view", params=auth | {"query": '""'}).json()
        [song] = sync["subsonic-response"]["searchResult3"]["song"]
        assert client.get("/rest/stream.view", params=auth | {"id": song["id"]}).content == path.read_bytes()
    finally:
        finish.set()
    assert done(client)["status"] == "done"
    assert tracks(client, album) == [track]
    assert index(client)["total"] == 2
    assert client.get("/api/library/folders").json()[0]["id"] == folder


def remount(client, folder_id):
    """Leave the index as a restart does: same files, but every device and inode number is out of date."""
    from sqlmodel import Session, select

    from flacflow.db.models import LibraryAlbum, LibraryFolder, LibraryTrack

    def renumber(signature):
        return ":".join(["1", "2", *signature.split(":")[2:]])

    with Session(client.app.state.engine) as session:
        session.get(LibraryFolder, folder_id).identity = "1:2"
        for track in session.exec(select(LibraryTrack)):
            track.signature = renumber(track.signature)
        for album in session.exec(select(LibraryAlbum)):
            album.sample_signature = renumber(album.sample_signature)
        session.commit()


def saved_identity(client, folder_id):
    from sqlmodel import Session

    from flacflow.db.models import LibraryFolder

    with Session(client.app.state.engine) as session:
        return session.get(LibraryFolder, folder_id).identity


def count_reads(monkeypatch):
    names = []
    digest = library._content_digest
    monkeypatch.setattr(library, "_content_digest", lambda path, *args: (names.append(path.name), digest(path, *args))[1])
    return names


def test_restart_keeps_library_available_without_reading_audio(client, settings, make_flac, monkeypatch):
    from sqlmodel import Session

    from flacflow.db.models import LibraryTrack

    root = settings.export_flac / "Music"
    path = tagged(make_flac, root / "Album" / "01.flac")
    path.with_suffix(".lrc").write_text("[00:01.00]Line", encoding="utf-8")
    (path.parent / "cover.jpg").write_bytes(jpeg_bytes())
    folder = add(client, root)
    album = index(client)["items"][0]["id"]
    before = tracks(client, album)
    _, auth = credentials(client, fmt="FLAC")
    client.put(ADMIN, json={"enabled": True})
    remount(client, folder)

    assert tracks(client, album) == before
    assert client.get("/api/library/folders").json()[0]["available"]
    assert client.get(f"/api/library/albums/{album}/cover").status_code == 200
    assert client.get(f"/api/library/tracks/{before[0]['id']}/lyrics").json()["synced_lyrics"] == "[00:01.00]Line"
    assert client.get("/rest/stream.view", params=auth | {"id": before[0]["id"]}).content == path.read_bytes()

    reads = count_reads(monkeypatch)
    assert refresh(client, folder)["status"] == "done"
    assert reads == [] and tracks(client, album) == before
    assert saved_identity(client, folder) != "1:2"

    # An index from before checksums were added keeps its track IDs too.
    with Session(client.app.state.engine) as session:
        session.get(LibraryTrack, before[0]["id"]).content_sha256 = None
        session.commit()
    remount(client, folder)
    assert refresh(client, folder)["status"] == "done"
    assert reads == ["01.flac"] and tracks(client, album) == before


def test_restart_keeps_absent_tracks_until_reviewed(client, settings, make_flac):
    root = settings.export_flac / "Music"
    tagged(make_flac, root / "Album" / "01.flac")
    gone = tagged(make_flac, root / "Album" / "02.flac", title="Second", TRACKNUMBER="2")
    alone = tagged(make_flac, root / "Other" / "01.flac", album="Other")
    folder = add(client, root)
    albums = {a["title"]: a["id"] for a in index(client)["items"]}
    before = {title: tracks(client, aid) for title, aid in albums.items()}
    gone.unlink()
    shutil.rmtree(alone.parent)
    remount(client, folder)

    for _ in range(2):  # a later scan must not drop them either
        assert refresh(client, folder)["status"] == "done"
        assert [t["issue"] for t in tracks(client, albums["Études"])] == [None, "missing"]
        assert [t["issue"] for t in tracks(client, albums["Other"])] == ["missing"]
        assert {t: [r["id"] for r in tracks(client, a)] for t, a in albums.items()} == {
            t: [r["id"] for r in rows] for t, rows in before.items()}
        [view] = client.get("/api/library/folders").json()
        assert (view["albums"], view["tracks"]) == (2, 3)
        assert {a["title"]: a["track_count"] for a in index(client)["items"]} == {"Études": 2, "Other": 1}

    body = {"scope": "albums", "ids": list(albums.values())}
    preview = client.post("/api/library/missing", json=body).json()
    assert sorted(preview["paths"]) == sorted([str(gone), str(alone)])
    assert client.post("/api/library/missing", json=body | {"token": preview["token"]}).json() == {"removed": 2}
    [view] = client.get("/api/library/folders").json()
    assert (view["albums"], view["tracks"]) == (1, 1)
    assert refresh(client, folder)["status"] == "done"
    assert saved_identity(client, folder) != "1:2"


def test_empty_mount_never_reports_tracks_as_deleted(client, settings, make_flac):
    root = settings.export_flac / "Music"
    tagged(make_flac, root / "01.flac")
    folder = add(client, root)
    album = index(client)["items"][0]["id"]
    root.rename(root.with_name("Original"))
    root.mkdir()
    remount(client, folder)
    assert tracks(client, album)[0]["issue"] == "rootChanged"
    assert not client.get("/api/library/folders").json()[0]["available"]
    assert client.post("/api/library/missing", json={"scope": "albums", "ids": [album]}).json()["paths"] == []
    result = refresh(client, folder)
    assert result["status"] == "error" and result["error"]["code"] == "library.mount_changed"
    assert index(client)["total"] == 1


def test_file_moved_between_disks_stays_available_and_is_read_once(client, settings, make_flac, monkeypatch):
    root = settings.export_flac / "Music"
    path = tagged(make_flac, root / "01.flac")
    tagged(make_flac, root / "02.flac", title="Second", TRACKNUMBER="2")
    folder = add(client, root)
    album = index(client)["items"][0]["id"]
    before = tracks(client, album)
    shutil.copy2(path, path.with_suffix(".tmp")).replace(path)
    assert tracks(client, album) == before
    reads = count_reads(monkeypatch)
    for _ in range(2):
        assert refresh(client, folder)["status"] == "done"
    assert reads == ["01.flac"] and tracks(client, album) == before


def test_scan_reuses_checksums_from_verified_exports(client, settings, make_flac, monkeypatch):
    from sqlmodel import Session

    from flacflow.core.history import fingerprint
    from flacflow.db.models import HistoryFile, HistoryRun

    root = settings.export_flac / "Music"
    known = tagged(make_flac, root / "01.flac")
    edited = tagged(make_flac, root / "02.flac", title="Second", TRACKNUMBER="2")
    unverified = tagged(make_flac, root / "03.flac", title="Third", TRACKNUMBER="3")
    with Session(client.app.state.engine) as session:
        run = HistoryRun()
        session.add(run)
        session.flush()
        for path in (known, edited, unverified):
            size, mtime, sha = fingerprint(path)
            session.add(HistoryFile(run_id=run.id, destination="flac", dest_path=str(path), size=size, sha256=sha,
                                    mtime_ns=mtime - (path == edited),
                                    status="written" if path == unverified else "verified"))
        session.commit()
    reads = count_reads(monkeypatch)
    add(client, root)
    assert sorted(reads) == ["02.flac", "03.flac"]


def test_indexing_a_real_export_does_not_read_the_audio_again(client, settings, library, monkeypatch):
    from test_cleanup import export

    open_ws(client)
    export(client, ["Blue"])
    exported = list(settings.export_flac.rglob("*.flac"))
    reads = count_reads(monkeypatch)
    add(client, settings.export_flac)
    assert exported and reads == []
    assert client.get("/api/library/folders").json()[0]["tracks"] == len(exported)



def test_family_match_is_advisory_and_does_not_depend_on_track_titles(client, settings, make_flac):
    tagged(make_flac, settings.source / "Acquisti" / "New" / "01.flac", title="First")
    root = settings.export_flac / "Collection"
    path = tagged(make_flac, root / "Older" / "01.flac", title="First (Remaster)", album="Études (Expanded Edition)")
    audio = FLAC(path)
    audio.info.sample_rate = 96000
    audio.save()
    add(client, root)
    open_ws(client)
    [matches] = client.get("/api/library/matches").json()["albums"].values()
    [match] = matches
    assert match["basis"] == ["family"] and match["different_edition"] and match["different_resolution"]
    assert match["matched_tracks"] == 0
    assert match["kind"] == "metadata"


def test_purchase_alternate_is_advisory_until_explicitly_paired(client, settings, make_flac):
    import subprocess

    voices = settings.source / "Acquisti" / "New purchase"
    tagged(make_flac, voices / "01.flac", title="Night (Acoustic Version)")
    root = settings.export_flac / "Collection"
    root.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=770:duration=1",
                    "-metadata", "album=Études", "-metadata", "artist=Künstler", "-metadata", "albumartist=Künstler",
                    "-metadata", "title=Night", "-metadata", "track=1", str(root / "01.flac")], check=True)
    add(client, root)
    open_ws(client)
    [aid] = client.get("/api/library/matches").json()["albums"]
    [candidate] = index(client)["items"]
    url = f"/api/library/matches/{aid}/{candidate['id']}"
    data = client.get(url).json()
    [left], [right] = data["left"], data["right"]
    assert left["target"] is None and "suggestion" not in left
    assert left["comparison"]["id"] == right["id"] and left["comparison"]["reason"] == "alternate"
    for target in (None, right["id"], None):
        pairs = {str(left["id"]): target}
        response = client.post(url, json=dict(token=data["token"], action="review", pairs=pairs, suffix=""))
        assert response.is_success, response.text
        assert client.get(url).json()["choice"]["pairs"] == pairs
