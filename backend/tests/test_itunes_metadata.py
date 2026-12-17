"""Use the JSON fixtures to exercise iTunes metadata without contacting any provider."""

from urllib.parse import urlsplit

import pytest
from test_export import open_ws
from test_intl_titles import _q, _quiet_network, album_id, field, japanese, use  # noqa: F401 - autouse fixture

from flacflow.core import intl_titles, online_fill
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


@pytest.mark.parametrize(("evidence", "wrong_same_day"), [
    ("matches", False), ("matches", True), ("different_duration", True), ("duplicate_position", False),
])
def test_international_titles_checks_track_durations_before_preferring_a_different_date(monkeypatch, evidence, wrong_same_day):
    # This artist has two four-track EPs. Both offer a complete set of Latin titles by position alone.
    unrelated = {**COLLECTION, "collectionId": 1355557274, "collectionName": "A Parallel Universe - EP",
                 "artistName": "Jyocho", "collectionArtistName": "Jyocho", "releaseDate": "2018-03-21T07:00:00Z"}
    correct = {**unrelated, "collectionId": 1719047624, "collectionName": "Guide and Devote EP",
               "releaseDate": "2024-01-10T08:00:00Z"}
    if wrong_same_day:
        unrelated["releaseDate"] = "2024-01-15T07:00:00Z"
    local_titles = ["導き、捧げて", "人だった", "栄えた都市", "惑星かぞえて"]
    wrong_titles = ["A Parallel Universe", "Pure Circle", "Euclid", "A Parallel Definition"]
    expected_titles = ["Guide and Devote", "Ex Human", "A Flourished City", "Counting Planets"]
    album = identity.AlbumIn("JYOCHO", "JYOCHO", "導き、捧げて e.p", "2024-01-15", [
        identity.TrackIn(i, 1, i, duration, title)
        for i, (title, duration) in enumerate(zip(local_titles, [201.0, 223.0, 160.0, 340.0], strict=True), 1)
    ])
    tags = {t.id: {"ALBUM": [album.album], "ARTIST": [album.artist], "TITLE": [t.title]} for t in album.tracks}

    def jyocho(url):
        if urlsplit(url).netloc != "itunes.apple.com":
            return None
        params = _q(url)
        if params["entity"] == "musicArtist":
            return {"results": [{"artistId": 1172744866, "artistName": "Jyocho"}]}
        if params["entity"] == "album":
            return {"results": [unrelated, correct] if params["country"] == "us" else []}
        if params["id"] == str(correct["collectionId"]):
            collection, titles = correct, expected_titles
            milliseconds = [201000, 223493, 160507, 355000 if evidence == "different_duration" else 340000]
        else:
            collection, titles = unrelated, wrong_titles
            milliseconds = [286493, 311053, 338373, 165653]
        return {"results": [collection, *[
            {"wrapperType": "track", "kind": "song", "collectionId": collection["collectionId"],
             "discNumber": 1, "trackNumber": 3 if collection is correct and evidence == "duplicate_position" and i == 4 else i,
             "trackName": title, "trackTimeMillis": duration}
            for i, (title, duration) in enumerate(zip(titles, milliseconds, strict=True), 1)
        ]]}

    use(monkeypatch, musicbrainz, jyocho)
    result = intl_titles.search(album, tags, "test", itunes=True)
    releases = {r["id"]: r for r in result["release_candidates"]}
    assert releases["itunes:1355557274"]["confidence"] == "low"
    if wrong_same_day:
        assert releases["itunes:1355557274"]["tracklist_matches"] is False
        assert releases["itunes:1355557274"]["date_matches"] is True
    fields = [field(result, "ALBUM", album.album), *(field(result, "TITLE", t) for t in local_titles)]
    if evidence == "matches":
        assert result["chosen"] == "itunes:1719047624" == result["release_candidates"][0]["id"]
        chosen = releases[result["chosen"]]
        assert chosen["confidence"] == "full" and chosen["tracklist_matches"] is True
        assert chosen["date_checked"] is True and chosen["date_matches"] is False
        assert chosen["provides"] == {"album": True, "artist": True, "tracks": 4, "tracks_total": 4}
        artist = field(result, "ARTIST", "JYOCHO")
        assert artist["recommended"] is None
        assert any(c["value"] == "Jyocho" and c.get("edition_style") and c["release"] == chosen["id"]
                   for c in artist["candidates"])
        assert [f["candidates"][f["recommended"]]["value"] for f in fields] == ["Guide and Devote EP", *expected_titles]
    else:
        assert releases["itunes:1719047624"]["confidence"] == "low"
        assert all(f["recommended"] is None for f in fields)

    # The verified recording and the commercial edition have independent confidence.
    metadata, _ = online_fill.identify(album, None, None, None, "", "test", itunes=True)
    assert {r.id: r.confidence for r in metadata.releases} == {
        "1355557274": "low", "1719047624": "low",
    }
