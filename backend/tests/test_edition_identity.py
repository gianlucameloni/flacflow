from sqlmodel import Session, select
from test_library import add, index, refresh, tagged

from flacflow.core.editions import family_key, split_title
from flacflow.db.models import LibraryAlbum, LibraryTrack


def test_family_is_only_evidence():
    for label in ("Spectrum (Expanded Edition)", "Spectrum [Deluxe Edition]", "Spectrum - 2024 Remaster"):
        assert family_key("Aria Nova", label) == family_key("aria nova", "Spectrum")
    for title in ("Spectrum (2024)", "Spectrum (Live in Berlin)", "Spectrum - Side B", "(Deluxe Edition)"):
        assert split_title(title) == (title, "")
    assert family_key("other", "Spectrum") != family_key("Aria Nova", "Spectrum")


def test_refresh_keeps_distinct_copies_and_ids(client, settings, make_flac):
    root = settings.export_flac
    for i, label in enumerate(["Standard", "Standard", "Expanded Edition", "2024 Remaster"]):
        tagged(make_flac, root / str(i) / "01.flac", album="Spectrum", EDITION=label)
    folder = add(client, root)
    before = index(client)
    assert before["total"] == 4
    assert {a["edition_tag"] for a in before["items"]} == {"Standard", "Expanded Edition", "2024 Remaster"}
    with Session(client.app.state.engine) as session:
        assert len(set(session.exec(select(LibraryAlbum.family_key)))) == 1
        ids = set(session.exec(select(LibraryTrack.id)))
        for track in session.exec(select(LibraryTrack)):
            assert track.bit_depth
            track.header_revision = 2
        session.commit()
    assert refresh(client, folder)["status"] == "done"
    with Session(client.app.state.engine) as session:
        assert set(session.exec(select(LibraryTrack.id))) == ids


def test_publication_index_preserves_ids_and_explains_partial_fields(client, settings, make_flac, monkeypatch):
    from test_library import open_ws

    from flacflow.core import library

    incoming = settings.source / "Acquisti" / "New"
    tagged(make_flac, incoming / "01.flac", album="Spectrum", UPC="012345678905", CATNO="CAT-1")
    root = settings.export_flac / "Collection"
    for i in (1, 2):
        tags = {"CATALOGNUMBER": "CAT-2", "EAN": "0012345678905", "DISCOGS_RELEASEID": "23456"}
        if i == 1:
            tags["MEDIA"] = "CD"
        tagged(make_flac, root / f"{i}.flac", album="Other title", TRACKNUMBER=str(i), **tags)
    fid = add(client, root)
    [other] = index(client, q="CAT-2")["items"]
    with Session(client.app.state.engine) as session:
        original = set()
        for track in session.exec(select(LibraryTrack)):
            original.add(track.id)
            track.header_revision = 3
            track.album_tags = {}
            session.add(track)
        session.commit()
    assert refresh(client, fid)["status"] == "done"
    monkeypatch.setattr(library, "read_track", lambda *_: (_ for _ in ()).throw(AssertionError("header reread")))
    assert refresh(client, fid)["status"] == "done"
    detail = client.get(f"/api/library/albums/{other['id']}").json()
    assert {t["id"] for t in detail["tracks"]} == original
    assert detail["album"]["publication"]["DISCOGS_RELEASE_ID"]["value"] == "23456"
    open_ws(client)
    [(aid, matches)] = client.get("/api/library/matches").json()["albums"].items()
    assert "barcode_key" in matches[0]["basis"]
    assert "CATALOGNUMBER" in matches[0]["publication_differences"]
    assert "BARCODE" not in matches[0]["publication_differences"]
    data = client.get(f"/api/library/matches/{aid}/{other['id']}").json()
    assert data["publication"]["indexed"]["MEDIA"]["status"] == "partial"


def test_local_catalog_and_translated_album_keys(client, settings, make_flac):
    from test_library import open_ws

    from flacflow.core.external_ids import keys
    from flacflow.db.models import LibraryEvidence

    root = settings.export_flac / "Collection"
    tagged(make_flac, root / "1.flac", album="Night", ALBUM_ORIGINAL="夜", QOBUZ_ALBUM_ID="ab123")
    tagged(make_flac, settings.source / "Acquisti" / "New" / "a.flac", album="夜", QOBUZ_ALBUM_ID="ab123")
    fid = add(client, root)
    open_ws(client)
    [[candidate]] = client.get("/api/library/matches").json()["albums"].values()
    assert {"family", "external"} <= set(candidate["basis"])
    assert not keys([{"QOBUZ_ALBUM_ID": ["ab123"]}, {}])
    assert not keys([{"QOBUZ_ALBUM_ID": ["../ab"]}])
    assert keys([{"QOBUZ_ALBUM_NUMERIC_ID": ["123"]}]) != keys([{"QOBUZ_ALBUM_ID": ["123"]}])
    assert refresh(client, fid)["status"] == "done"
    with Session(client.app.state.engine) as s:
        assert len(s.exec(select(LibraryEvidence)).all()) == 3
    assert client.delete(f"/api/library/folders/{fid}").is_success
    with Session(client.app.state.engine) as s:
        assert not s.exec(select(LibraryEvidence)).all()
