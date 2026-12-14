import json

import pytest
from conftest import jpeg_bytes
from sqlmodel import Session, select
from test_cleanup import album_id
from test_export import open_ws, plan, run_export
from test_export import paths as _paths  # noqa: F401
from test_library import add, tagged

from flacflow.core.subsonic_catalog import catalog, variants
from flacflow.db.models import LibraryTrack


def test_catalog_browse_search_and_genres(client, settings, make_flac):
    root = settings.export_flac / "Catalog"
    first = tagged(make_flac, root / "First" / "Disc 1" / "01.flac", title="Étoile", GENRE="Jazz")
    tagged(make_flac, root / "First" / "Disc 2" / "01.flac", title="Encore", GENRE="Jazz")
    (first.parent.parent / "cover.jpg").write_bytes(jpeg_bytes())
    tagged(make_flac, root / "Other" / "01.flac", album="A new album", DATE="2024", GENRE="Folk")
    folder = add(client, root)

    with Session(client.app.state.engine) as session:
        def request(method, **params):
            value = catalog(session, settings, method, params, "")
            assert str(root) not in json.dumps(value)
            return value

        assert request("getMusicFolders") == {"musicFolders": {"musicFolder": [{"id": folder, "name": "Catalog"}]}}
        [entry] = request("getArtists")["artists"]["index"]
        [artist] = entry["artist"]
        assert entry["name"] == "K" and artist["albumCount"] == 2 and artist["name"] == "Künstler"
        assert request("getArtists", musicFolderId=str(folder + 1))["artists"]["index"] == []
        recent, older = request("getArtist", id=artist["id"])["artist"]["album"]
        assert recent["name"] == "A new album" and recent["year"] == 2024
        assert older["name"] == "Études" and older["genre"] == "Jazz" and older["songCount"] == 2
        assert older["id"] == older["coverArt"]
        album = request("getAlbum", id=older["id"])["album"]
        assert album["artistId"] == artist["id"]
        one, two = album["song"]
        assert one["discNumber"] == 1 and two["discNumber"] == 2
        assert one["suffix"] == "flac" and one["contentType"] == "audio/flac"
        assert request("getSong", id=one["id"]) == {"song": one}
        assert request("getMusicDirectory", id=album["id"])["directory"]["child"] == album["song"]
        assert request("getMusicDirectory", id=artist["id"])["directory"]["child"][1]["title"] == "Études"
        results = request("search3", query="e\u0301toile KÜNSTLER")["searchResult3"]
        assert results == {"artist": [], "album": [], "song": [one]}
        assert request("search3", query="Catalog")["searchResult3"]["song"] == []
        for empty in ("", '""'):
            sync = request("search3", query=empty, songCount="0", albumCount="1", albumOffset="1")
            assert sync["searchResult3"] == {"artist": [artist], "album": [older], "song": []}
        assert request("search2", query="études")["searchResult2"]["album"][0]["isDir"]
        assert request("getAlbumList2", type="byYear", fromYear="2024", toYear="2018")["albumList2"]["album"] == [
            recent, older,
        ]
        assert request("getAlbumList2", type="byGenre", genre="jazz")["albumList2"]["album"] == [older]
        assert request("getGenres")["genres"]["genre"] == [
            {"value": "Folk", "songCount": 1, "albumCount": 1},
            {"value": "Jazz", "songCount": 2, "albumCount": 1},
        ]
        assert request("getSongsByGenre", genre="jazz", count="1", offset="1")["songsByGenre"]["song"] == [two]
        assert request("getRandomSongs", fromYear="2020", size="1")["randomSongs"]["song"][0]["albumId"] == recent["id"]
        with pytest.raises(KeyError):
            request("getAlbum", id="99999")
        with pytest.raises(ValueError):
            request("getAlbumList2", type="newest", offset="-1")
        with pytest.raises(NotImplementedError):
            request("startScan")


def test_preferred_export_versions_and_fixed_physical_ids(client, settings, library):
    open_ws(client)
    run_export(client, plan(client, album_ids=[album_id(client, "Night")]))
    flac_folder = add(client, settings.export_flac)
    add(client, settings.export_mp3)

    with Session(client.app.state.engine) as session:
        def get_album(preferred, **params):
            payload = catalog(session, settings, "getAlbumList2", {"type": "newest", **params}, preferred)
            [item] = payload["albumList2"]["album"]
            return catalog(session, settings, "getAlbum", {"id": item["id"]}, preferred)["album"]

        best = get_album("")
        mp3 = get_album("MP3")
        assert get_album("MP3", musicFolderId=str(flac_folder)) == best
        assert best["id"] != mp3["id"] and best["artistId"] == mp3["artistId"]
        assert best == catalog(session, settings, "getAlbum", {"id": best["id"]}, "MP3")["album"]
        first = best["song"][0]
        second = mp3["song"][0]
        assert first["suffix"] == "flac" and second["suffix"] == "mp3" and first["title"] == second["title"]
        assert variants(session, settings, int(first["id"]), "MP3") == [int(second["id"]), int(first["id"])]
        assert variants(session, settings, int(second["id"]), "") == [int(first["id"]), int(second["id"])]
        album_track = session.get(LibraryTrack, int(first["id"]))
        album_track.duration += 5
        session.commit()
        payload = catalog(session, settings, "getAlbumList2", {"type": "newest"}, "MP3")
        assert len(payload["albumList2"]["album"]) == 2
        assert variants(session, settings, int(first["id"]), "MP3") == [int(first["id"])]


def test_reference_and_revoked_roots_are_hidden(client, settings, make_flac, tmp_path):
    reference = tmp_path / "Reference"
    settings.reference_roots = str(reference)
    reference_file = tagged(make_flac, reference / "01.flac", album="Private")
    add(client, reference)
    exported = tagged(make_flac, settings.export_flac / "Public" / "01.flac", album="Public")
    export_id = add(client, settings.export_flac)

    with Session(client.app.state.engine) as session:
        indexed = {track.path: track.id for track in session.exec(select(LibraryTrack))}
        private = indexed[str(reference_file)]
        public = indexed[str(exported)]
        assert variants(session, settings, private, "") == []
        payload = catalog(session, settings, "getMusicFolders", {}, "")
        assert [f["id"] for f in payload["musicFolders"]["musicFolder"]] == [export_id]
        payload = catalog(session, settings, "search3", {"query": "private"}, "")
        assert payload["searchResult3"] == {"artist": [], "album": [], "song": []}
        assert variants(session, settings, public, "") == [public]
        settings.export_roots = str(settings.export_mp3)
        settings.reference_roots = f"{reference},{settings.export_flac}"
        assert catalog(session, settings, "getMusicFolders", {}, "") == {"musicFolders": {"musicFolder": []}}
        with pytest.raises(KeyError):
            catalog(session, settings, "getSong", {"id": str(public)}, "")
        assert variants(session, settings, public, "") == []
