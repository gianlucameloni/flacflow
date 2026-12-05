from flacflow.core import tags as T
from flacflow.core.overlay import TagOp, apply_ops, modified_keys


def test_case_insensitive_lookup_and_set_keeps_spelling():
    tags = {"Artist": ["A"], "TITLE": ["t"]}
    assert T.get_values(tags, "ARTIST") == ["A"]
    out = T.set_values(tags, "artist", ["B", "C"])
    assert out == {"Artist": ["B", "C"], "TITLE": ["t"]}
    assert tags == {"Artist": ["A"], "TITLE": ["t"]}  # not mutated


def test_merge_duplicate_keys_first_spelling_wins():
    merged = T.merge_duplicate_keys(
        [("Artist", "A"), ("TITLE", "t"), ("ARTIST", "B"), ("artist", "C")]
    )
    assert merged == {"Artist": ["A", "B", "C"], "TITLE": ["t"]}


def test_rename_keeps_position_and_merges():
    tags = {"A": ["1"], "B": ["2"], "C": ["3"]}
    assert list(T.rename_key(tags, "b", "X").items()) == [("A", ["1"]), ("X", ["2"]), ("C", ["3"])]
    merged = T.rename_key(tags, "A", "c")
    assert merged == {"B": ["2"], "C": ["3", "1"]}
    assert T.rename_key({"Artist": ["a"]}, "artist", "ARTIST") == {"ARTIST": ["a"]}


def test_set_empty_removes_and_values_with_equals_untouched():
    tags = {"COMMENT": ["a=b=c"]}
    assert T.get_first(tags, "comment") == "a=b=c"
    assert T.set_values(tags, "Comment", []) == {}
    out = apply_ops({}, [TagOp("set", "X", ["k=v=w"])])
    assert out == {"X": ["k=v=w"]}


def test_leading_int():
    assert T.leading_int("3/12") == 3
    assert T.leading_int(" 02") == 2
    assert T.leading_int("x") is None and T.leading_int(None) is None


def test_modified_keys():
    orig = {"Artist": ["a"], "OLD": ["x"], "SAME": ["s"]}
    cur = {"ARTIST": ["a"], "SAME": ["s"], "NEW": ["n"]}
    assert sorted(modified_keys(orig, cur)) == ["ARTIST", "NEW", "OLD"]


def test_read_flac_preserves_key_case_and_equals(make_flac):
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        p = make_flac(Path(d) / "a.flac", [("Artist", "A"), ("artist", "B"), ("TITLE", "E=mc2")])
        info = T.read_flac(p)
    assert info.tags == {"Artist": ["A", "B"], "TITLE": ["E=mc2"]}
    assert info.sample_rate == 44100 and info.bit_depth == 16
