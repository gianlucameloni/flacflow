"""Cross-destination preview contracts for the export planner."""

from conftest import hash_tree
from test_cleanup import album_id
from test_export import open_ws, plan
from test_export_opus_aac_playlists import put_profile
from test_integrity import wait_integrity


def test_shared_folder_preview_is_repeatable_and_read_only(client, settings, library):
    open_ws(client)
    wait_integrity(client)
    profile = put_profile(
        client,
        flac={"cover_jpg": True, "extra_files": True, "extra_exts": ["pdf"], "manifest": True,
              "checksums": "both", "playlist": True},
        mp3={"cover_jpg": True, "playlist": True, "base_path": str(settings.export_flac)},
    )
    ids = [album_id(client, "Blue")]
    folder = settings.export_flac / "RINA" / "Blue"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "COVER.jpg").write_bytes(b"existing")
    before = hash_tree(settings.export_flac), hash_tree(library)
    first = plan(client, ("mp3", "flac"), ids, profile, raw=True)
    again = plan(client, ("flac", "mp3"), ids, profile, raw=True)
    assert first["ok"] and first["token"] == again["token"]
    assert [(i["destination"], i["path"], i["exists"], i["shared"]) for i in first["covers"]] == [
        ("flac", "RINA/Blue/COVER.jpg", True, False),
        ("mp3", "RINA/Blue/COVER.jpg", False, True),
    ]
    assert first["existing_count"] == 1
    for group in ("items", "covers", "extras", "manifests", "checksums", "playlists"):
        assert first[group] and first[group] == again[group]
        assert all(i["path"].startswith("RINA/Blue/") for i in first[group])
    assert [i["path"] for i in first["playlists"]] == ["RINA/Blue/Blue.m3u8", "RINA/Blue/Blue (MP3).m3u8"]
    assert (hash_tree(settings.export_flac), hash_tree(library)) == before


def test_split_album_files_follow_the_same_groups(client, library, settings):
    open_ws(client)
    wait_integrity(client)
    night = album_id(client, "Night")
    tracks = client.get(f"/api/albums/{night}/tracks").json()["tracks"]
    edit = {"track_id": tracks[0]["id"], "ops": [{"op": "set", "key": "ARTIST", "values": ["Other"]}]}
    response = client.post("/api/tracks/edit", json={"items": [edit]})
    assert response.status_code == 200, response.text
    profile = put_profile(client, flac={"cover_jpg": True, "checksums": "both", "playlist": True, "manifest": True})
    preview = plan(client, ("flac",), [night], profile)
    for group in ("covers", "manifests", "playlists", "checksums"):
        folders = [item["path"].rsplit("/", 1)[0] for item in preview[group]]
        assert sorted(folders) == sorted(["Other/Night/Disc 1", "Yuki/Night"] * (2 if group == "checksums" else 1))
    assert not (settings.export_flac / "Other").exists()


def test_replacing_existing_playlist_invalidates_overwrite_approval(client, settings, library):
    open_ws(client)
    wait_integrity(client)
    profile = put_profile(client, flac={"playlist": True})
    ids = [album_id(client, "Blue")]
    playlist = settings.export_flac / "RINA/Blue/Blue.m3u8"
    playlist.parent.mkdir(parents=True, exist_ok=True)
    playlist.write_bytes(b"first")
    first = plan(client, ("flac",), ids, profile)
    playlist.write_bytes(b"replacement")
    second = plan(client, ("flac",), ids, profile)
    assert first["ok"] and second["ok"]
    assert first["existing_count"] == second["existing_count"] == 1
    assert first["playlists"] == second["playlists"]
    assert first["token"] != second["token"]
    assert playlist.read_bytes() == b"replacement"
