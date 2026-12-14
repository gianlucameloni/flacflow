"""Use the JSON fixtures to exercise iTunes metadata without contacting any provider."""

from urllib.parse import urlsplit

from test_export import open_ws
from test_intl_titles import _q, _quiet_network, album_id, field, japanese, use  # noqa: F401 - autouse fixture

from flacflow.core import online_fill
from flacflow.core.online import http, identity

COLLECTION = {
    "collectionId": 12345,
    "wrapperType": "collection",
    "collectionName": "Night",
    "artistName": "Yuki",
    "collectionArtistName": "Yuki",
    "trackCount": 4,
    "releaseDate": "2020-05-01T12:00:00Z",
    "primaryGenreName": "Pop",
}


def musicbrainz(url):
    if urlsplit(url).netloc == "musicbrainz.org":
        return {"artists": [], "releases": []}
    return None


def itunes(url):
    parsed = urlsplit(url)
    if parsed.netloc != "itunes.apple.com":
        return None
    params = _q(url)
    if params["entity"] == "musicArtist":
        return {"results": [{"artistId": 111, "artistName": "ユキ"}]}
    if params["entity"] == "album":
        records = [COLLECTION] if params.get("country") == "us" else []
        return {"results": records}
    if parsed.path == "/lookup" and params["entity"] == "song":
        assert params["id"] == "12345"
        tracks = [
            {"wrapperType": "track", "kind": "song", "collectionId": 12345, "trackName": name,
             "discNumber": disc, "trackNumber": number, "artistName": "Yuki"}
            for name, disc, number in (("One", 1, 1), ("Two (Instrumental)", 1, 2), ("Three", 2, 1), ("Four", 2, 2))
        ]
        return {"results": [COLLECTION, *tracks]}
    return {"results": []}


def test_itunes_metadata_requires_opt_in_for_reviews_and_edition_comparison(client, library, monkeypatch):
    open_ws(client)
    aid = album_id(client, "Night")
    japanese(client, aid)
    net = use(monkeypatch, musicbrainz, itunes)
    base = f"/api/albums/{aid}"
    ref = {"release": "itunes:12345"}
    settings = "/api/settings/general"

    assert client.get(settings).json()["itunes_metadata"] is False
    assert client.put(settings, json={"itunes_covers": True}).status_code == 200
    assert client.get(f"{base}/online-fill", params=ref).json()["asked"] == ["MusicBrainz"]
    assert client.get(f"{base}/intl-titles", params=ref).json()["chosen"] is None
    assert client.get(f"{base}/edition-evidence", params=ref).status_code == 422
    assert net.hosts("itunes.apple.com") == []

    assert client.put(settings, json={"itunes_metadata": True, "itunes_covers": False}).status_code == 200
    metadata = client.get(f"{base}/online-fill", params=ref).json()
    assert metadata["asked"] == ["MusicBrainz", "iTunes"]
    assert metadata["chosen"] == ref["release"]
    assert metadata["release_candidates"][0]["store"] == "US"
    assert any(f["tag"] == "ALBUMARTIST" and f["value"] == "Yuki" for f in metadata["fields"])
    evidence = client.get(f"{base}/edition-evidence", params=ref).json()
    assert [t["title"] for t in evidence["tracks"]] == ["One", "Two (Instrumental)", "Three", "Four"]
    assert evidence["error"] is None
    comparison = client.get(f"{base}/online-fill", params={**ref, "mode": "edition"}).json()
    assert comparison["fields"] and all(not row["ticked"] for row in comparison["fields"])
    international = client.get(f"{base}/intl-titles").json()
    assert international["sources"]["itunes"] == "ok" and international["chosen"] == ref["release"]
    one = field(international, "TITLE", "一")
    assert one["candidates"][one["recommended"]]["source"] == "itunes"
    two = field(international, "TITLE", "二")
    assert two["candidates"][0]["confidence"] == "low" and two["recommended"] is None
    audio = client.get(f"{base}/tracks").json()["tracks"]
    assert all("TITLE_INTL" not in t["tags"] for t in audio)

    calls = len(net.hosts("itunes.apple.com"))
    assert client.put(settings, json={"itunes_metadata": False}).status_code == 200
    http.clear_cache()
    assert client.get(f"{base}/online-fill").json()["chosen"] is None
    assert client.get(f"{base}/intl-titles").json()["chosen"] is None
    assert client.get(f"{base}/edition-evidence", params=ref).status_code == 422
    assert len(net.hosts("itunes.apple.com")) == calls


def test_upc_lookup_supplies_an_itunes_release_only_with_opt_in(monkeypatch):
    net = use(monkeypatch, musicbrainz, itunes)
    album = identity.AlbumIn("Yuki", "Yuki", "Night", "", [])
    no_result, by_barcode = online_fill.identify(album, "012345678905", None, None, "", "test")
    assert not by_barcode and no_result.chosen is None and not net.hosts("itunes.apple.com")
    result, by_barcode = online_fill.identify(album, "012345678905", None, None, "", "test", itunes=True)
    assert by_barcode and result.chosen and result.chosen.ref == "itunes:12345"
    assert _q(net.hosts("itunes.apple.com")[0])["upc"] == "012345678905"
