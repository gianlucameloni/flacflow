import shutil

from test_export import open_ws

from flacflow.core.versions import _matches
from flacflow.db.models import Track


def track(name="", digest=None, **tags):
    data = {"ARTIST": "Yuki", "ALBUM": name, **tags}
    return Track(
        current_tags={k: [v] for k, v in data.items()},
        duration=120,
        audio_md5=digest,
        sample_rate=44100,
        bit_depth=16,
        channels=2,
    )


def test_dont_infer_transitive_matches():
    a, b, c = track("other", "a" * 32), track("Ａlbum X", "a" * 32), track(" album  x ")
    c.duration += 4
    assert _matches({1: [a], 2: [b], 3: [c]}, {}) == [
        {"album_ids": [1, 2], "reasons": ["audio", "durations"]},
        {"album_ids": [2, 3], "reasons": ["metadata"]},
    ]
    c.current_tags = {}
    assert len(_matches({1: [a], 2: [b], 3: [c]}, {})) == 1


def test_audio_requires_complete_matching_multiset_and_formats():
    a, b = track(digest="a" * 32), track(digest="b" * 32)
    assert _matches({1: [a, b], 2: [b, a]}, {})
    assert not _matches({1: [a, b, b], 2: [b, a, a]}, {})
    for digest in (None, "0" * 32, "bad"):
        unknown = track(digest=digest)
        assert not _matches({1: [a, unknown], 2: [a, unknown]}, {})
    b.audio_md5 = a.audio_md5
    b.sample_rate *= 2
    assert not _matches({1: [a], 2: [b]}, {})
    b.sample_rate = a.sample_rate
    b.lossy = True
    assert not _matches({1: [a], 2: [b]}, {})


def test_shared_references_are_independent():
    mbid = "01234567-abcd-0123-4567-0123456789ab"
    a = track(
        MUSICBRAINZ_ALBUMID=mbid,
        MUSICBRAINZ_RELEASEGROUPID=mbid,
        BARCODE="0123456789",
        TITLE="Intro",
    )
    albums = {1: [a], 2: [a]}
    assert _matches(albums, dict.fromkeys(albums, "discogs:42"))[0]["reasons"] == [
        "release",
        "group",
        "selection",
        "barcode",
        "durations",
    ]


def test_two_purchases(client, settings, make_flac):
    root = settings.source / "Acquisti"
    src = make_flac(root / "OTOTOY/Album X/01.flac", [("ARTIST", "Yuki"), ("ALBUM", "Album X")])
    dest = root / "Qobuz/Yuki/Album X/01.flac"
    dest.parent.mkdir(parents=True)
    shutil.copyfile(src, dest)
    make_flac(root / "Unrelated/01.flac", [("ALBUM", "Other")])
    make_flac(root / "Unrelated/02.flac", [("ALBUM", "Other")])
    open_ws(client)
    data = client.get("/api/workspace/versions").json()
    assert len(data["groups"]) == 1
    assert data["groups"][0]["reasons"] == ["audio", "metadata", "durations"]
    assert len(data["albums"]) == 2
    for album in data["albums"].values():
        assert album["bytes"] == src.stat().st_size
        assert album["tracks"][0]["audio"] == 1
