from flacflow.core.track_coverage import coverage
from flacflow.db.models import Track


def row(n, disc=1, total=None, current=None, discs=None):
    original = {"TRACKNUMBER": [str(n)], "DISCNUMBER": [str(disc)]}
    if total:
        original["TOTALTRACKS"] = [str(total)]
    if discs:
        original["DISCTOTAL"] = [str(discs)]
    changed = {**original, "TRACKTOTAL": [str(current)]} if current else original
    if current:
        changed.pop("TOTALTRACKS", None)
    return Track(original_tags=original, current_tags=changed)


def test_partial_even_after_computing_local_totals():
    [disc] = coverage([row(1, total=4, current=2), row(3, total=4, current=2)])["rows"]
    assert disc["state"] == "partial" and disc["missing"] == [2, 4]
    assert disc["original"] == [4] and disc["current"] == [2]
    assert coverage([row(1, current=1)])["rows"][0]["state"] == "unknown"


def test_continuous_and_per_disc_totals():
    for tracks in ([row(1, 1, 2), row(2, 2, 2)], [row(1, 1, 1), row(1, 2, 1)]):
        assert [x["state"] for x in coverage(tracks)["rows"]] == ["complete", "complete"]
    assert coverage([row("1/1", discs=2)])["rows"][0]["state"] == "partial"
    assert coverage([row("1/1")])["rows"][0]["state"] == "complete"


def test_ambiguous_totals_and_special_numbers():
    assert coverage([row(1, total=2), row(2, total=3)])["rows"][0]["state"] == "conflict"
    assert coverage([row(1), row(1)])["rows"][0]["state"] == "inconsistent"
    assert coverage([row(0)])["rows"][0]["state"] != "complete"
    assert coverage([row(16, 2, 18)])["rows"][0]["state"] == "unknown"
