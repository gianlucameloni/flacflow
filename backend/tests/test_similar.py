import json
from urllib.parse import parse_qs, urlsplit

from test_library import add, index, tagged, tracks

from flacflow.core.online import http, similar

SEED = "a74b1b7f-71a5-4011-9441-d0b5e4122711"
OTHER = "5b11f4ce-a62d-471e-81fc-a69a8278c7da"


def test_recommendations_by_request_only(client, settings, make_flac, monkeypatch):
    http.clear_cache()
    urls = []

    def get(url, headers):
        urls.append(url)
        assert url.startswith("https://labs.api.listenbrainz.org/")
        if "acr-lookup" in url:
            assert parse_qs(urlsplit(url).query) == {"artist_credit_name": ["Künstler"], "recording_name": ["Opening"]}
            return json.dumps([{"artist_credit_name": "Künstler", "recording_name": "Opening",
                                "artist_mbids": [SEED], "recording_mbid": SEED}]).encode()
        rec = {"recording_name": "Track", "recording_mbid": OTHER, "artist_credit_name": "Band"}
        artist = {"name": "Band", "artist_mbid": OTHER}
        row = dict(rec if "similar-recordings" in url else artist, reference_mbid=SEED)
        return json.dumps([row, None, row, dict(row, reference_mbid=OTHER)]).encode()

    monkeypatch.setattr(http, "_open", get)
    monkeypatch.setattr(similar._GATE, "wait", lambda: None)
    root = settings.export_flac / "Private"
    path = tagged(make_flac, root / "Private.flac", LYRICS="private")
    add(client, root)
    track = tracks(client, index(client)["items"][0]["id"])[0]
    endpoint = f"/api/library/tracks/{track['id']}/similar/"
    assert not urls
    for kind, name in (("artist", "Band"), ("recording", "Track")):
        result = client.post(endpoint + kind).json()
        assert result["matched"] and len(result["items"]) == 1
        assert result["items"][0]["name"] == name
    assert len(urls) == 3 and all("private" not in url.lower() for url in urls)
    assert client.post(endpoint + "unknown").status_code == 422
    path.unlink()
    assert client.post(endpoint + "artist").status_code == 404
    http.clear_cache()


def test_no_guessing_or_sending_filenames(monkeypatch):
    assert not similar.suggest({"ARTIST": ["A", "B"]}, "artist", "test")["matched"]
    monkeypatch.setattr(similar, "_rows", lambda *a, **k: [
        {"artist_credit_name": "A", "recording_name": "T", "artist_mbids": [SEED, OTHER]},
    ])
    assert not similar.suggest({"ARTIST": ["A"], "TITLE": ["T"]}, "artist", "test")["matched"]
    assert similar.suggest({"MUSICBRAINZ_TRACKID": [SEED]}, "recording", "test") == {"matched": True, "items": []}
