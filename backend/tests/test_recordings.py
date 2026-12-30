from flacflow.core.recordings import align, recording


def track(i, title="Night", number=1, audio=None, seconds=100, **tags):
    return recording(
        dict(id=i, title=title, number=number, duration=seconds, disc=1, tags=tags), audio
    )


def test_audio_wins_globally():
    a, b = track(1), track(2, "Other", 2, "abc")
    for rows in ([a, b], [b, a]):
        assert align(rows, [track(3, audio="abc")]) == {1: (None, "uncertain"), 2: (3, "audio")}


def test_cross_script_without_translation_or_rewriting():
    a = track(1, TITLE_ORIGINAL=["夜"])
    b = track(2, "夜")
    assert align([a], [b]) == {1: (2, "metadata")}
    assert align([track(3, "夜", TITLE_INTL=["Night"])], [track(4)]) == {3: (4, "metadata")}
    assert align([a], [track(2, "夜", seconds=150)]) == {1: (None, "uncertain")}
    assert align([a], [b, track(3)]) == {1: (None, "uncertain")}


def test_unique_isrc_and_conflicts():
    a = track(1, ISRC=["us-sm1-25-04031"])
    b = track(2, "夜 (Remastered)", 2, ISRC=["USSM12504031"])
    assert align([a], [b]) == {1: (2, "ISRC")}
    assert align([a], [b, track(3, ISRC=["USSM12504031"])]) == {1: (None, "uncertain")}
    for values in (["USSM12504032"], ["ABCDEFGHIJKL"], ["USSM12504031", "USSM12504032"]):
        assert align([a], [track(4, ISRC=values)]) == {1: (None, "uncertain")}


def test_recording_id_not_release_track_id():
    mid = ["497ae150-78fc-4ed8-b85c-570a6f1b83fa"]
    assert align(
        [track(1, MUSICBRAINZ_TRACKID=mid)], [track(2, "Other", MUSICBRAINZ_TRACKID=mid)]
    ) == {1: (2, "MUSICBRAINZ_TRACKID")}
    assert not align(
        [track(1, MUSICBRAINZ_RELEASETRACKID=mid)],
        [track(2, "Other", MUSICBRAINZ_RELEASETRACKID=mid)],
    )


def test_repeated_pcm_requires_unambiguous_metadata():
    a, b = track(1, audio="abc"), track(2, "Two", 2, "abc")
    c = track(3, audio="abc")
    for rows in ([a, b], [b, a]):
        assert align(rows, [c]) == {1: (3, "audio")}
    assert align([a, track(4, audio="abc")], [c]) == {1: (None, "uncertain"), 4: (None, "uncertain")}


def test_repeated_pcm_with_missing_numbers_requires_a_unique_title():
    left = [track(1, "Opening", 1, "abc"), track(2, "Static", 2, "abc")]
    right = [track(3, "Static", None, "abc"), track(4, "Opening", None, "abc")]
    assert align(left, right) == {1: (4, "audio"), 2: (3, "audio")}
    assert align(left, right + [track(5, "Static", None, "abc")])[2] == (None, "uncertain")


def test_store_track_id_never_matches_an_album_id():
    a = track(1, QOBUZ_TRACK_ID=["55"])
    assert align([a], [track(2, "Other", QOBUZ_TRACK_ID=["55"])]) == {1: (2, "provider")}
    assert not align([a], [track(2, "Other", QOBUZ_ALBUM_NUMERIC_ID=["55"])])


def test_local_store_recording_requires_consensus():
    one = track(1, QOBUZ_TRACK_ISRC=["USSM12504031"])
    two = track(2, "Other", ISRC=["USSM12504031"])
    assert align([one], [two]) == {1: (2, "ISRC")}
    conflict = track(1, ISRC=["USSM12504031"], QOBUZ_TRACK_ISRC=["USSM12504032"])
    assert align([conflict], [two]) == {1: (None, "uncertain")}
