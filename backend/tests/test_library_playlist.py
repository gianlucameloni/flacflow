from __future__ import annotations

from conftest import hash_tree
from mutagen.flac import FLAC
from test_library import add, index, tagged, tracks


def test_playlist_availability_and_m3u8_use_current_library_permissions(client, settings, make_flac):
    root = settings.export_flac / "Playlist"
    first = tagged(make_flac, root / "01 Prélude.flac")
    second = tagged(make_flac, root / "02\nmovement.flac", title="Interlude\nLive")
    folder_id = add(client, root)
    [album] = index(client)["items"]
    one, two = [track["id"] for track in tracks(client, album["id"])]
    missing = two + 100
    payload = {"track_ids": [two, missing, one, two]}
    availability_url = "/api/library/tracks/availability"
    export_url = "/api/library/playlists/m3u8"
    original = hash_tree(root)
    assert client.post(availability_url, json=payload).json() == {
        str(one): "available", str(two): "available", str(missing): "missing",
    }
    export = client.post(export_url, json=payload)
    assert export.status_code == 200
    assert export.json()["skipped"] == 1
    lines = export.json()["contents"].splitlines()
    assert lines[0] == "#EXTM3U"
    assert lines[1].endswith("Künstler - Interlude Live")
    assert lines[2::2] == [second.as_uri(), str(first), second.as_uri()]
    assert hash_tree(root) == original

    changed = FLAC(second)
    changed["TITLE"] = ["Changed"]
    changed.save()
    assert client.post(availability_url, json=payload).json() == {
        str(one): "available", str(two): "stale", str(missing): "missing",
    }
    updated = client.post(export_url, json=payload).json()
    assert updated["skipped"] == 3 and updated["contents"].splitlines()[2::2] == [str(first)]

    offline = root.with_name("Offline")
    root.rename(offline)
    assert client.post(availability_url, json=payload).json() == {
        str(one): "offline", str(two): "offline", str(missing): "missing",
    }
    assert client.post(export_url, json=payload).json() == {"contents": "#EXTM3U\n", "skipped": 4}
    assert client.delete(f"/api/library/folders/{folder_id}").status_code == 204
    assert set(client.post(availability_url, json=payload).json().values()) == {"missing"}
    for invalid in ([], [0], ["1"], [1] * 5001):
        assert client.post(export_url, json={"track_ids": invalid}).status_code == 422
