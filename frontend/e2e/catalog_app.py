"""Isolate MusicBrainz, Discogs and Apple catalog requests inside the Playwright server."""
import os

from flacflow.core import intl_titles
from flacflow.core.online import http, identity
from flacflow.main import create_app

url = os.environ["FLACFLOW_LRCLIB_URL"] + "/ws/2"
identity.MUSICBRAINZ_URL = http.MUSICBRAINZ_URL = intl_titles.MUSICBRAINZ_URL = url
app = create_app()


def apple_catalog(ua, *, lookup=False, **params):
    """Both stores resolve the ID, but only JP lists this edition in search and has songs."""
    jp = params.get("country") == "jp"
    artist = "ロクデナシ" if jp else "Rokudenashi"
    album = {
        "wrapperType": "collection", "collectionId": 1599674591, "collectionName": "ただ声一つ - Single",
        "artistName": artist, "collectionArtistName": artist, "trackCount": 1, "releaseDate": "2021-12-22",
    }
    if lookup and params.get("id") == "1599674591" and params.get("entity") == "song":
        song = {
            "wrapperType": "track", "kind": "song", "collectionId": 1599674591,
            "trackName": "ただ声一つ", "artistName": artist, "discNumber": 1, "trackNumber": 1,
            "trackTimeMillis": 2500,
        }
        return {"results": [album, song] if jp else [album]}
    if jp and params.get("entity") == "album" and "One Voice" in params.get("term", ""):
        return {"results": [album]}
    return {"results": []}


http.itunes_json = apple_catalog


def discogs_catalog(path, token, ua):
    """The release lists the artist once and omits the track-level artist credits."""
    if token != "solo-artist-test":
        return {}
    if path.startswith("/database/search"):
        return {"results": [{"id": 38754273, "country": "Japan"}]}
    if path == "/releases/38754273":
        return {
            "id": 38754273, "title": "I Looked By The Reflection Of The Moon", "country": "Japan",
            "artists": [{"name": "Uchu-Conbini"}],
            "tracklist": [{"position": f"{disc}-{n}", "title": f"Track {n}", "duration": "0:03"}
                          for disc in (1, 2) for n in (1, 2, 3)],
        }
    return {}


identity._discogs_json = discogs_catalog
