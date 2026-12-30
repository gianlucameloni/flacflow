from __future__ import annotations

import contextlib
import copy

import pytest
from conftest import txt

from flacflow.core.providers import SEED_COMMON, SEED_PROVIDERS, provider_score
from flacflow.core.rules import (
    REGISTRY,
    AlbumContext,
    TrackState,
    describe_rule_types,
    get_rule_type,
)
from flacflow.core.rules.pipeline import RuleSpec, diff_track, run_pipeline
from flacflow.db.models import Provider


def track(i: int, tags: dict | None = None, filename: str | None = None, folder="Album", **kw) -> TrackState:
    fn = filename or f"{i:02d} t{i}.flac"
    return TrackState(
        id=i,
        filename=fn,
        rel_path=f"Acq/{folder}/{fn}",
        folder_name=folder,
        disc_folder=kw.get("disc_folder"),
        suggested_disc=kw.get("suggested_disc"),
        tags=copy.deepcopy(tags or {}),
        pictures=kw.get("pictures", []),
    )


def album(*tracks: TrackState, provider: str | None = None) -> AlbumContext:
    return AlbumContext(1, "Acq/Album", "Album", provider, list(tracks))


def run(rule: str, ctx: AlbumContext, **params):
    rt = get_rule_type(rule)
    assert rt is not None
    return rt.run(ctx, rt.params_model(**params))


# ---------------------------------------------------------------- registry


def test_registry_has_all_types_and_schemas():
    expected = {
        "canonicalize_genres", "split_values",
        "tag_from_path", "normalize_keys", "split_total", "strip_patterns", "tag_whitelist",
        "tag_blacklist", "tag_replace", "tag_case", "tag_set", "compute_totals", "pad_numbers",
        "picture_policy", "check_required", "check_numbering", "normalize_unicode", "parse_work_movement",
        "check_consistency", "split_feat", "sort_tags", "compilation", "normalize_date",
    }  # fmt: skip
    assert set(REGISTRY) == expected
    kinds = {"string", "bool", "enum", "list[string]", "regex", "template"}
    for s in describe_rule_types():
        assert s["label"] and s["description"]
        for f in s["fields"]:
            assert f["kind"] in kinds and f["label"]
            if f["kind"] == "enum":
                assert f["options"]
    assert {t for t, r in REGISTRY.items() if r.is_check} == {
        "check_required", "check_numbering", "check_consistency",
    }


def test_rules_do_not_mutate_input():
    ctx = album(track(1, {"Artist": ["x"], "TRACKNUMBER": ["1/2"], "TITLE": ["a (Album Version)"]}))
    snap = copy.deepcopy(ctx.tracks[0].tags)
    for name in REGISTRY:
        rt = REGISTRY[name]
        with contextlib.suppress(Exception):
            rt.run(ctx, rt.params_model())
        assert ctx.tracks[0].tags == snap, name


def test_invalid_params():
    with pytest.raises(ValueError):
        REGISTRY["tag_from_path"].params_model(pattern="(")
    with pytest.raises(ValueError):
        REGISTRY["tag_set"].params_model(tag="X", value="{oops")
    with pytest.raises(ValueError):
        REGISTRY["pad_numbers"].params_model(digits="3")
    with pytest.raises(ValueError):
        REGISTRY["strip_patterns"].params_model(patterns=["regex:("])


# ---------------------------------------------------------------- tag_from_path


def test_tag_from_path_ototoy_only_if_empty():
    rx = r"^(?P<disc>\d+)_(?P<track>\d+)_(?P<title>.+)$"
    ctx = album(
        track(1, {"TITLE": ["Keep"]}, "1_01_Opening.flac"),
        track(2, {}, "2_03_Return.flac"),
        track(3, {}, "weird.flac"),
    )
    res = run("tag_from_path", ctx, pattern=rx)
    t1, t2, t3 = res.tracks
    assert t1.tags == {"TITLE": ["Keep"], "DISCNUMBER": ["1"], "TRACKNUMBER": ["1"]}
    assert t2.tags == {"DISCNUMBER": ["2"], "TRACKNUMBER": ["3"], "TITLE": ["Return"]}
    assert t3.tags == {}
    assert [(w.track_id, w.severity) for w in res.warnings] == [(3, "info")]


def test_tag_from_path_overwrite_aliases_and_custom_group():
    ctx = album(
        track(1, {"title": ["old"], "ARTIST": ["old"]}, "Art - Alb - 07 Song.flac"),
    )
    rx = r"^(?P<artist>.+?) - (?P<album>.+?) - (?P<track>\d+) (?P<title>.+)$"
    res = run("tag_from_path", ctx, pattern=rx, mode="overwrite")
    tags = res.tracks[0].tags
    assert tags["title"] == ["Song"]  # existing spelling kept
    assert tags["ARTIST"] == ["Art"] and tags["ALBUM"] == ["Alb"] and tags["TRACKNUMBER"] == ["7"]
    res = run("tag_from_path", ctx, pattern=r"(?P<label>[A-Z][a-z]+) -", mode="overwrite")
    assert res.tracks[0].tags["LABEL"] == ["Art"]


def test_tag_from_path_sources():
    t = track(1, {}, "x.flac", folder="CD1 - Hello")
    r = run("tag_from_path", album(t), pattern=r"^CD(?P<disc>\d+) - (?P<album>.+)$", source="folder")
    assert r.tracks[0].tags == {"DISCNUMBER": ["1"], "ALBUM": ["Hello"]}
    r = run("tag_from_path", album(t), pattern=r"Acq/(?P<album>[^/]+)/", source="path")
    assert r.tracks[0].tags == {"ALBUM": ["CD1 - Hello"]}
    r = run("tag_from_path", album(track(1, {}, "a.b.flac")), pattern=r"^(?P<title>.+)$")
    assert r.tracks[0].tags["TITLE"] == ["a.b"]  # stem only


def test_tag_from_path_empty_existing_value_counts_as_empty():
    r = run("tag_from_path", album(track(1, {"TITLE": [" "]}, "01 - A.flac")), pattern=r"^\d+ - (?P<title>.+)$")
    assert r.tracks[0].tags["TITLE"] == ["A"]


# ---------------------------------------------------------------- normalize_keys / split_total


def test_normalize_keys_merges_in_order_and_dedupes():
    ctx = album(track(1, {"Artist": ["A"], "title": ["T"], "ARTIST": ["A", "B"], "Artist ": ["C"]}))
    tags = run("normalize_keys", ctx).tracks[0].tags
    assert tags == {"ARTIST": ["A", "B"], "TITLE": ["T"], "ARTIST ": ["C"]}
    assert list(tags) == ["ARTIST", "TITLE", "ARTIST "]


def test_split_total():
    ctx = album(
        track(1, {"TRACKNUMBER": ["3/12"], "DISCNUMBER": ["1/2"]}),
        track(2, {"TRACKNUMBER": ["4/12"], "TRACKTOTAL": ["10"]}),
        track(3, {"tracknumber": ["5"]}),
        track(4, {"TRACKNUMBER": ["06 / 12"]}),
    )
    res = run("split_total", ctx)
    t1, t2, t3, t4 = (t.tags for t in res.tracks)
    assert t1 == {"TRACKNUMBER": ["3"], "DISCNUMBER": ["1"], "TRACKTOTAL": ["12"], "DISCTOTAL": ["2"]}
    assert t2["TRACKNUMBER"] == ["4"] and t2["TRACKTOTAL"] == ["10"]
    assert t3 == {"tracknumber": ["5"]}
    assert t4["TRACKNUMBER"] == ["06"] and t4["TRACKTOTAL"] == ["12"]
    assert [w.track_id for w in res.warnings] == [2]
    only_disc = run("split_total", ctx, track=False)
    assert only_disc.tracks[0].tags["TRACKNUMBER"] == ["3/12"]


# ---------------------------------------------------------------- strip_patterns


def test_strip_patterns_literal_ci_regex_and_order():
    ctx = album(
        track(1, {"TITLE": ["Song (album version (explicit)) "]}),
        track(2, {"TITLE": ["Other (192kHz24bit)"], "ALBUM": ["X (192kHz24bit)"]}),
        track(3, {"TITLE": ["Live 2020-01-02"]}),
        track(4, {"TITLE": ["(Album Version)"]}),
    )
    res = run(
        "strip_patterns",
        ctx,
        patterns=[" (Album Version (Explicit))", " (192kHz24bit)", r"regex:\s*\d{4}-\d{2}-\d{2}", "(Album Version)"],
    )
    assert [t.tags["TITLE"] for t in res.tracks] == [["Song"], ["Other"], ["Live"], ["(Album Version)"]]
    assert res.tracks[1].tags["ALBUM"] == ["X (192kHz24bit)"]  # only TITLE by default
    assert [w.track_id for w in res.warnings] == [4]
    res = run("strip_patterns", ctx, patterns=[" (192kHz24bit)"], tags=["title", "album"])
    assert res.tracks[1].tags["ALBUM"] == ["X"]


def test_strip_patterns_targets_each_row_in_order():
    ctx = album(track(1, {
        "TITLE": ["Song (Explicit) (Live)"], "Album": ["Happier Than Ever (Explicit)", "Other (Live)"],
        "SUBTITLE": ["Bonus (Live)"], "COMMENT": ["  Keep  "],
    }))
    result = run("strip_patterns", ctx, patterns=["(Explicit)", r"regex: \(Live\)$", "Keep", "Bonus"],
                 pattern_tags=[["TITLE", "ALBUM"], ["title", "SUBTITLE"], [], ["subtitle"]])
    assert result.tracks[0].tags == {
        "TITLE": ["Song"], "Album": ["Happier Than Ever", "Other (Live)"],
        "SUBTITLE": ["Bonus (Live)"], "COMMENT": ["  Keep  "],
    }
    assert len(result.warnings) == 1
    with pytest.raises(ValueError):
        REGISTRY["strip_patterns"].params_model(patterns=["a"], pattern_tags=[[], []])


def test_strip_patterns_literal_special_chars_not_regex():
    r = run("strip_patterns", album(track(1, {"TITLE": ["a (x) b"]})), patterns=[" (x)"])
    assert r.tracks[0].tags["TITLE"] == ["a b"]


# ---------------------------------------------------------------- whitelist / blacklist / replace


def test_whitelist_blacklist_case_insensitive():
    ctx = album(track(1, {"Artist": ["a"], "ENCODER": ["x"], "title": ["t"]}))
    assert run("tag_whitelist", ctx, tags=["artist", "TITLE"]).tracks[0].tags == {"Artist": ["a"], "title": ["t"]}
    assert run("tag_blacklist", ctx, tags=["encoder"]).tracks[0].tags == {"Artist": ["a"], "title": ["t"]}
    assert run("tag_whitelist", ctx, tags=[]).tracks[0].tags == {}


def test_tag_replace():
    ctx = album(track(1, {"TITLE": ["Hello  World"], "ALBUM": ["hello"]}))
    r = run("tag_replace", ctx, tags=["TITLE"], find=r"\s{2,}", replace=" ")
    assert r.tracks[0].tags["TITLE"] == ["Hello World"]
    r = run("tag_replace", ctx, tags=["*"], find="hello", replace="Bye", ignore_case=True)
    assert r.tracks[0].tags == {"TITLE": ["Bye  World"], "ALBUM": ["Bye"]}
    r = run("tag_replace", ctx, tags=["TITLE"], find=r"(\w+)\s+(\w+)", replace=r"\2 \1")
    assert r.tracks[0].tags["TITLE"] == ["World Hello"]


# ---------------------------------------------------------------- tag_case


@pytest.mark.parametrize(
    "mode,inp,out",
    [
        ("title", "the lord of the rings", "The Lord of the Rings"),
        ("title", "A TALE OF TWO CITIES", "A Tale of Two Cities"),
        ("title", "what are we waiting for", "What Are We Waiting For"),
        ("title", "don't stop (live at the o2)", "Don't Stop (Live at the O2)"),
        ("title", "well-known song to", "Well-Known Song To"),
        ("title", "the end of the", "The End of The"),
        ("title", "坂本龍一 - a song", "坂本龍一 - A Song"),
        ("title", "ア・ソング", "ア・ソング"),
        ("title", "rock 'n' roll", "Rock 'N' Roll"),
        ("lower", "HeLLo", "hello"),
        ("upper", "hello ß", "HELLO SS"),
        ("sentence", "hELLO wORLD. again", "Hello world. again"),
        ("sentence", "(live) take", "(Live) take"),
    ],
)
def test_tag_case(mode, inp, out):
    r = run("tag_case", album(track(1, {"TITLE": [inp]})), mode=mode)
    assert r.tracks[0].tags["TITLE"] == [out]


def test_tag_case_custom_exceptions_and_tags():
    ctx = album(track(1, {"TITLE": ["a day in the life"], "ALBUM": ["x of y"]}))
    r = run("tag_case", ctx, tags=["title"], exceptions=["day"])
    assert r.tracks[0].tags["TITLE"] == ["A day In The Life"]
    assert r.tracks[0].tags["ALBUM"] == ["x of y"]


# ---------------------------------------------------------------- tag_set


def test_tag_set_template_only_if_empty_and_overwrite():
    ctx = album(
        track(1, {"ARTIST": ["A"], "TRACKNUMBER": ["3"]}),
        track(2, {"ARTIST": ["B"], "ALBUMARTIST": ["Keep"]}),
        track(3, {}),
    )
    res = run("tag_set", ctx, tag="ALBUMARTIST", value="{artist}")
    assert res.tracks[0].tags["ALBUMARTIST"] == ["A"]
    assert res.tracks[1].tags["ALBUMARTIST"] == ["Keep"]
    assert "ALBUMARTIST" not in res.tracks[2].tags and [w.track_id for w in res.warnings] == [3]
    res = run("tag_set", ctx, tag="albumartist", value="{albumartist|artist}", mode="overwrite")
    assert res.tracks[1].tags["ALBUMARTIST"] == ["Keep"]
    res = run("tag_set", ctx, tag="SORT", value="{track:02}/{ext}-{provider}", mode="overwrite")
    assert res.tracks[0].tags["SORT"] == ["03/flac-"]
    res = run("tag_set", album(track(1, {}), provider="OTOTOY"), tag="X", value="{provider}: a/b")
    assert res.tracks[0].tags["X"] == ["OTOTOY: a/b"]  # no sanitizing


def test_tag_set_multidisc_is_album_level():
    ctx = album(track(1, {"DISCNUMBER": ["1"]}), track(2, {"DISCNUMBER": ["2"]}))
    res = run("tag_set", ctx, tag="D", value="{multidisc?Disc {disc}}")
    assert [t.tags["D"] for t in res.tracks] == [["Disc 1"], ["Disc 2"]]


# ---------------------------------------------------------------- compute_totals / pad_numbers


def test_compute_totals():
    ctx = album(
        track(1, {"DISCNUMBER": ["1"], "TRACKNUMBER": ["1"]}),
        track(2, {"DISCNUMBER": ["1"], "TRACKNUMBER": ["2"], "TRACKTOTAL": ["9"]}),
        track(3, {"DISCNUMBER": ["2"], "TRACKNUMBER": ["1"]}),
    )
    res = run("compute_totals", ctx)
    assert res.tracks[0].tags["TRACKTOTAL"] == ["2"] and res.tracks[0].tags["DISCTOTAL"] == ["2"]
    assert res.tracks[1].tags["TRACKTOTAL"] == ["9"]
    assert res.tracks[2].tags["TRACKTOTAL"] == ["1"]
    assert [w.track_id for w in res.warnings] == [2]


def test_compute_totals_uses_suggested_disc_and_defaults():
    ctx = album(track(1, {}, suggested_disc=1), track(2, {}, suggested_disc=2), track(3, {}, suggested_disc=2))
    res = run("compute_totals", ctx)
    assert [t.tags["TRACKTOTAL"] for t in res.tracks] == [["1"], ["2"], ["2"]]
    assert res.tracks[0].tags["DISCTOTAL"] == ["2"]
    single = run("compute_totals", album(track(1, {}), track(2, {})))
    assert single.tracks[0].tags == {"TRACKTOTAL": ["2"], "DISCTOTAL": ["1"], "DISCNUMBER": ["1"]}


def test_compute_totals_discnumber_from_folders_and_single_disc():
    ctx = album(track(1, {}, suggested_disc=1), track(2, {}, suggested_disc=2))
    res = run("compute_totals", ctx)
    assert [t.tags["DISCNUMBER"] for t in res.tracks] == [["1"], ["2"]]
    # an existing DISCNUMBER is kept
    res = run("compute_totals", album(track(1, {"DISCNUMBER": ["3"]}), track(2, {})))
    assert res.tracks[0].tags["DISCNUMBER"] == ["3"]


def test_compute_totals_albumartist_ignores_guests():
    ctx = album(
        track(1, {"ARTIST": ["Rina Ocean"]}),
        track(2, {"ARTIST": ["rina  ocean (feat. Kai)"]}),
        track(3, {"ARTIST": ["Rina Ocean ft. Mo"]}),
        track(4, {"ARTIST": ["Rina Ocean [featuring X]"]}),
    )
    res = run("compute_totals", ctx)
    assert {t.tags["ALBUMARTIST"][0] for t in res.tracks} == {"Rina Ocean"}


def test_compute_totals_albumartist_conservative():
    # genuinely different artists (and "A & B" is not split): nothing is set
    differ = run("compute_totals", album(track(1, {"ARTIST": ["A"]}), track(2, {"ARTIST": ["B"]})))
    assert "ALBUMARTIST" not in differ.tracks[0].tags
    amp = run("compute_totals", album(track(1, {"ARTIST": ["A & B"]}), track(2, {"ARTIST": ["A"]})))
    assert "ALBUMARTIST" not in amp.tracks[0].tags
    # an existing ALBUMARTIST on any track stops the rule; a track without ARTIST too
    has = run("compute_totals", album(track(1, {"ARTIST": ["A"], "ALBUMARTIST": ["Z"]}), track(2, {"ARTIST": ["A"]})))
    assert "ALBUMARTIST" not in has.tracks[1].tags
    none = run("compute_totals", album(track(1, {"ARTIST": ["A"]}), track(2, {})))
    assert "ALBUMARTIST" not in none.tracks[0].tags


def test_compilation_wins_over_compute_totals_in_the_seeded_order():
    types = [r["type"] for r in SEED_COMMON]
    assert types.index("compilation") < types.index("compute_totals")
    ctx = album(track(1, {"ARTIST": ["A"]}), track(2, {"ARTIST": ["B"]}))
    first = run("compilation", ctx)
    ctx2 = album(*first.tracks)
    second = run("compute_totals", ctx2)
    assert {t.tags["ALBUMARTIST"][0] for t in second.tracks} == {"Various Artists"}
    # a guest does not make a compilation
    guest = run("compilation", album(track(1, {"ARTIST": ["A"]}), track(2, {"ARTIST": ["A (feat. B)"]})))
    assert "COMPILATION" not in guest.tracks[0].tags


def test_pad_numbers():
    ctx = album(track(1, {"TRACKNUMBER": ["03"], "DISCNUMBER": ["1"]}), track(2, {"TRACKNUMBER": ["3/12"]}), track(3, {"TRACKNUMBER": ["x"]}))
    z = run("pad_numbers", ctx, digits="0")
    assert z.tracks[0].tags["TRACKNUMBER"] == ["3"] and z.tracks[1].tags["TRACKNUMBER"] == ["3/12"]
    p = run("pad_numbers", ctx, digits="2")
    assert p.tracks[0].tags == {"TRACKNUMBER": ["03"], "DISCNUMBER": ["01"]}
    assert p.tracks[1].tags["TRACKNUMBER"] == ["03/12"] and p.tracks[2].tags["TRACKNUMBER"] == ["x"]


# ---------------------------------------------------------------- picture_policy


def test_picture_policy():
    back = {"hash": "b", "type": 4}
    front = {"hash": "f", "type": 3}
    other = {"hash": "o", "type": 0}
    ctx = album(track(1, pictures=[back, front]), track(2, pictures=[back, other]), track(3, pictures=[]))
    r = run("picture_policy", ctx, mode="front_only")
    assert [t.pictures for t in r.tracks] == [[front], [back], []]
    assert [t.pictures for t in run("picture_policy", ctx, mode="remove_all").tracks] == [[], [], []]
    assert run("picture_policy", ctx, mode="keep_all").tracks[0].pictures == [back, front]


# ---------------------------------------------------------------- checks


def test_check_required():
    ctx = album(track(1, {"TITLE": ["a"], "ARTIST": [" "]}), track(2, {"title": ["b"], "ARTIST": ["x"]}))
    res = run("check_required", ctx, tags=["TITLE", "ARTIST"])
    assert [(w.track_id, txt(w.message)) for w in res.warnings] == [(1, "Tag mancante: ARTIST")]
    assert res.tracks[0].tags == ctx.tracks[0].tags  # state unchanged


def test_check_numbering():
    ctx = album(
        track(1, {"TRACKNUMBER": ["1"], "TRACKTOTAL": ["4"]}),
        track(2, {"TRACKNUMBER": ["1"], "TRACKTOTAL": ["4"]}),
        track(3, {"TRACKNUMBER": ["4"], "TRACKTOTAL": ["4"]}),
        track(4, {"TITLE": ["no number"]}),
    )
    msgs = [txt(w.message) for w in run("check_numbering", ctx).warnings]
    assert "Numero di traccia mancante" in msgs
    assert any("duplicato (1)" in m for m in msgs)
    assert any("tracce mancanti: 2, 3" in m for m in msgs)
    ok = album(*(track(i, {"TRACKNUMBER": [str(i)], "TRACKTOTAL": ["3"]}) for i in (1, 2, 3)))
    assert run("check_numbering", ok).warnings == []
    wrong_total = album(*(track(i, {"TRACKNUMBER": [str(i)], "TRACKTOTAL": ["5"]}) for i in (1, 2)))
    assert any("TRACKTOTAL (5)" in txt(w.message) for w in run("check_numbering", wrong_total).warnings)


def test_check_numbering_per_disc_and_disctotal():
    ctx = album(
        track(1, {"DISCNUMBER": ["1"], "TRACKNUMBER": ["1"], "DISCTOTAL": ["3"]}),
        track(2, {"DISCNUMBER": ["2"], "TRACKNUMBER": ["1"], "DISCTOTAL": ["3"]}),
        track(3, {"DISCNUMBER": ["2"], "TRACKNUMBER": ["3"], "DISCTOTAL": ["3"]}),
    )
    msgs = [txt(w.message) for w in run("check_numbering", ctx).warnings]
    assert "Disco 2: tracce mancanti: 2" in msgs
    assert not any("DISCTOTAL" in m for m in msgs)  # a total above the discs present is the always-on decision (summary.py)


# ---------------------------------------------------------------- pipeline / diff


def test_pipeline_sequential_and_disabled_and_errors():
    ctx = album(track(1, {"Artist": ["x"], "TRACKNUMBER": ["1/5"], "JUNK": ["z"]}))
    rules = [
        RuleSpec("normalize_keys"),
        RuleSpec("split_total"),
        RuleSpec("tag_whitelist", {"tags": ["ARTIST", "TRACKNUMBER", "TRACKTOTAL"]}),
        RuleSpec("tag_blacklist", {"tags": ["ARTIST"]}, enabled=False),
        RuleSpec("nope"),
        RuleSpec("tag_from_path", {"pattern": "("}),
    ]
    res = run_pipeline(ctx, rules)
    assert res.tracks[0].tags == {"ARTIST": ["x"], "TRACKNUMBER": ["1"], "TRACKTOTAL": ["5"]}
    assert sorted(w.severity for w in res.warnings) == ["error", "error"]
    # whitelist before normalize would behave differently => order matters
    rev = run_pipeline(ctx, [RuleSpec("tag_whitelist", {"tags": ["ARTIST"]}), RuleSpec("normalize_keys")])
    assert rev.tracks[0].tags == {"ARTIST": ["x"]}
    assert ctx.tracks[0].tags["Artist"] == ["x"]  # input untouched


def test_only_checks_mode():
    ctx = album(track(1, {"Artist": ["x"]}))
    res = run_pipeline(ctx, [RuleSpec("normalize_keys"), RuleSpec("check_required", {"tags": ["TITLE"]})], only_checks=True)
    assert res.tracks[0].tags == {"Artist": ["x"]}
    assert [txt(w.message) for w in res.warnings] == ["Tag mancante: TITLE"]


def test_diff_track_kinds():
    a = track(1, {"Artist": ["x"], "OLD": ["1"], "SAME": ["s"], "T": ["a"]}, pictures=[{"hash": "h", "type": 3}])
    b = track(1, {"ARTIST": ["x"], "NEW": ["2"], "SAME": ["s"], "T": ["b"]})
    d = diff_track(a, b)
    assert d is not None
    by = {e["key"]: e for e in d["tags"]}
    assert by["ARTIST"]["kind"] == "changed" and by["ARTIST"]["old_key"] == "Artist"
    assert by["NEW"]["kind"] == "added" and by["OLD"]["kind"] == "removed"
    assert by["T"]["old"] == ["a"] and by["T"]["new"] == ["b"] and "SAME" not in by
    assert d["pictures"] is not None
    assert diff_track(a, a.clone()) is None


# ---------------------------------------------------------------- seeds


def test_seed_definitions_valid():
    for p in SEED_PROVIDERS:
        for r in p["rules"]:
            REGISTRY[r["type"]].params_model(**r["params"])
    for r in SEED_COMMON:
        REGISTRY[r["type"]].params_model(**r["params"])
    assert [r["type"] for r in SEED_COMMON] == [
        "normalize_unicode", "normalize_keys", "split_total", "strip_patterns", "compilation",
        "normalize_date", "tag_whitelist", "compute_totals", "sort_tags", "check_consistency", "check_required",
    ]  # fmt: skip


def test_provider_score_and_hints():
    spec = RuleSpec("tag_from_path", {"pattern": r"^(?P<track>\d+) - (?P<title>.+)$"})
    ctx = album(track(1, {}, "01 - a.flac"), track(2, {}, "02 - b.flac"), track(3, {}, "zzz.flac"))
    prov = Provider(id=1, name="P", hints={})
    assert provider_score(ctx, prov, [spec]) == pytest.approx(0.3333, abs=1e-4)  # 0.5 * 2/3
    prov2 = Provider(id=2, name="Q", hints={"folder_regex": "album", "tags": [{"key": "COMMENT", "regex": "bandcamp"}]})
    assert provider_score(ctx, prov2, []) == 0.4  # folder only
    ctx.tracks[0].tags = {"comment": ["from Bandcamp"]}
    assert provider_score(ctx, prov2, []) == pytest.approx(1 - 0.6 * (1 - 0.8 / 3), abs=1e-4)


def test_genres_opt_in_literal_aliases_and_split():
    assert not any(rule["type"] == "canonicalize_genres" for rule in SEED_COMMON)
    values = ["  Hip  Hop ", "Hip-Hop", "Soul; jazz", " JAZZ ", "Pop/Rock", "A, B", "新  世代", "soul"]
    ctx = album(track(1, {"Genre": values, "STYLE": ["Hip Hop"]}), track(2))
    clean = run("canonicalize_genres", ctx)
    assert clean.tracks[0].tags["Genre"] == ["Hip Hop", *values[1:3], "JAZZ", "Pop/Rock", "A, B", "新 世代", "soul"]
    params = {"aliases": ["hip hop = Hip-Hop", "jazz = Jazz"], "split_semicolons": True}
    result = run("canonicalize_genres", ctx, **params)
    assert not result.warnings and not result.tracks[1].tags
    assert result.tracks[0].tags == {"Genre": ["Hip-Hop", "Soul", "Jazz", "Pop/Rock", "A, B", "新 世代"], "STYLE": ["Hip Hop"]}
    assert run("canonicalize_genres", album(*result.tracks), **params) == result
    assert ctx.tracks[0].tags["Genre"] == values


@pytest.mark.parametrize("aliases", [["jazz"], ["a="], ["=a"], ["a=b;c"], ["a=b", "A=c"], ["a=b", "b=c"], ["a=b", "b=a"]])
def test_genres_reject_ambiguous_aliases(aliases):
    with pytest.raises(ValueError):
        run("canonicalize_genres", album(track(1)), aliases=aliases)


def test_split_selected_values_roundtrip(tmp_path):
    import numpy as np
    import synth

    from flacflow.core.export.flac_writer import write_flac
    from flacflow.core.export.images import CoverOptions
    from flacflow.core.tags import get_values, read_flac

    assert not any(rule["type"] == "split_values" for rule in SEED_COMMON)
    ctx = album(track(1, {"Genre": ["Pop, Rock", "Jazz", "Pop"], "COMPOSER": ["Last, First; Someone"],
                          "TITLE_ORIGINAL": ["風, 空"], "TITLE_INTL": ["Wind, Sky"]}))
    result = run("split_values", ctx, tags=["genre", "TITLE_ORIGINAL", "TITLE_INTL"], separator="comma")
    assert result.tracks[0].tags == {**ctx.tracks[0].tags, "Genre": ["Pop", "Rock", "Jazz"]}
    assert run("split_values", album(*result.tracks), separator="comma") == result
    assert run("split_values", ctx, tags=["COMPOSER"]).tracks[0].tags["COMPOSER"] == ["Last, First", "Someone"]
    assert run("split_values", album(track(1, {"GENRE": ["Pop/Rock"]}))).tracks[0].tags["GENRE"] == ["Pop/Rock"]
    src = synth.write_flac(tmp_path / "source.flac", np.zeros((4410, 2)), 44100)
    out = tmp_path / "export.flac"
    write_flac(src, out, result.tracks[0].tags, [], CoverOptions("source"))
    assert get_values(read_flac(out).tags, "GENRE") == ["Pop", "Rock", "Jazz"]


def test_whitelist_protects_both_name_variants():
    tags = {"Title_Original": ["風"], "TITLE_INTL": ["Wind"]}
    assert run("tag_whitelist", album(track(1, tags)), tags=[]).tracks[0].tags == tags
