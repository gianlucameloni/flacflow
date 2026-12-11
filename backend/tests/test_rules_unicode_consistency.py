"""Phase 12: normalize_unicode, check_consistency, split_feat, NFC output paths."""

from __future__ import annotations

import unicodedata

from conftest import txt
from test_rules import album, run, track

from flacflow.core import template as tpl
from flacflow.core.export.planner import _norm_key

NFD = unicodedata.normalize("NFD", "Café Ångström")
NFC = unicodedata.normalize("NFC", "Café Ångström")


def tags_of(res, i=0):
    return res.tracks[i].tags


# ---------------------------------------------------------------- normalize_unicode


def test_nfc_values_and_idempotence():
    ctx = album(track(1, {"TITLE": [NFD], "ARTIST": ["x"]}))
    res = run("normalize_unicode", ctx)
    assert tags_of(res)["TITLE"] == [NFC] and NFD != NFC
    again = run("normalize_unicode", album(res.tracks[0]))
    assert tags_of(again) == tags_of(res)


def test_japanese_nfd_dakuten_composed():
    nfd = unicodedata.normalize("NFD", "ガッツ")  # カ + combining dakuten
    assert nfd != "ガッツ"
    assert tags_of(run("normalize_unicode", album(track(1, {"TITLE": [nfd]}))))["TITLE"] == ["ガッツ"]


def test_whitespace_collapse_trim_keeps_newlines():
    ctx = album(track(1, {"TITLE": ["  a \t  b　c  "], "LYRICS": ["l1  x\n\nl2 "]}))
    t = tags_of(run("normalize_unicode", ctx))
    assert t["TITLE"] == ["a b c"]
    assert t["LYRICS"] == ["l1 x\n\nl2"]
    off = tags_of(run("normalize_unicode", ctx, spaces=False))
    assert off["TITLE"] == ["  a \t  b　c  "]


def test_fullwidth_option_is_targeted_not_nfkc():
    val = "Ｈｅｌｌｏ　Ｗｏｒｌｄ！２０２６ ～ ㈱ ½ x² ｶﾀｶﾅ 日本語"
    off = tags_of(run("normalize_unicode", album(track(1, {"TITLE": [val]})), spaces=False))["TITLE"][0]
    assert off == val  # default: only NFC
    on = tags_of(run("normalize_unicode", album(track(1, {"TITLE": [val]})), fullwidth=True))["TITLE"][0]
    assert on == "Hello World!2026 ~ ㈱ ½ x² ｶﾀｶﾅ 日本語"  # ㈱, ½, ², halfwidth kana, CJK untouched


def test_target_tags_and_keys():
    ctx = album(track(1, {"TITLE": ["Ａ"], "ARTIST": ["Ｂ"]}))
    t = tags_of(run("normalize_unicode", ctx, fullwidth=True, tags=["title"]))
    assert t == {"TITLE": ["A"], "ARTIST": ["Ｂ"]}
    ctx = album(track(1, {NFD: ["v"]}))
    assert list(tags_of(run("normalize_unicode", ctx, keys=True))) == [NFC]
    assert list(tags_of(run("normalize_unicode", ctx))) == [NFD]


# ---------------------------------------------------------------- NFC paths


def test_render_path_nfc_and_collision_key():
    ctx = tpl.TemplateContext(tags={"ARTIST": [NFD], "TITLE": [unicodedata.normalize("NFD", "Über")]})
    res = tpl.render_path("{artist}/{title}", ctx)
    assert res.segments == [NFC, "Über"]
    assert all(unicodedata.is_normalized("NFC", s) for s in res.segments)
    assert _norm_key(NFD + "/A.flac") == _norm_key(NFC.upper() + "/a.flac")


# ---------------------------------------------------------------- check_consistency


def cons(*tag_sets, **params):
    ctx = album(*[track(i + 1, t) for i, t in enumerate(tag_sets)])
    return run("check_consistency", ctx, **params)


def test_consistency_clean_album():
    res = cons({"ALBUM": ["A"], "DATE": ["2020"]}, {"ALBUM": ["A"], "DATE": ["2020"]})
    assert res.warnings == []
    assert cons({"ALBUM": ["A"]}).warnings == []  # single track


def test_consistency_most_frequent_and_fix():
    res = cons({"ALBUM": ["A"]}, {"ALBUM": ["B"]}, {"ALBUM": ["B"]}, tags=["ALBUM"])
    (w,) = res.warnings
    assert w.track_id is None and w.severity == "warning" and w.rule == "check_consistency"
    assert w.data == {"fix": {"tag": "ALBUM", "values": ["B"]}}
    assert "«B»" in txt(w.message) and "2/3" in txt(w.message)
    assert [t.tags for t in res.tracks] == [{"ALBUM": ["A"]}, {"ALBUM": ["B"]}, {"ALBUM": ["B"]}]  # never edits


def test_consistency_tie_picks_first_seen():
    (w,) = cons({"ALBUM": ["Z"]}, {"ALBUM": ["A"]}, tags=["ALBUM"]).warnings
    assert w.data["fix"]["values"] == ["Z"]


def test_consistency_missing_policy():
    sets = [{"ALBUM": ["A"], "GENRE": ["Rock"]}, {"ALBUM": ["A"]}, {"ALBUM": ["A"], "GENRE": ["Rock"]}]
    # GENRE is not in missing_is_difference: absent tracks are ignored
    assert cons(*sets, tags=["GENRE"]).warnings == []
    (w,) = cons(*sets, tags=["GENRE"], missing_is_difference=["GENRE"]).warnings
    assert w.data["fix"] == {"tag": "GENRE", "values": ["Rock"]}
    # ALBUM missing on one track counts by default
    (w2,) = cons({"ALBUM": ["A"]}, {}, {"ALBUM": ["A"]}, tags=["ALBUM"]).warnings
    assert "ALBUM" in txt(w2.message) and w2.data["fix"]["values"] == ["A"]
    # all missing: nothing to report and no fix
    assert cons({}, {}, tags=["ALBUM"]).warnings == []


def test_consistency_form_only_differences():
    (w,) = cons({"ALBUM": ["Café"]}, {"ALBUM": [unicodedata.normalize("NFD", "Café")]}, {"ALBUM": [" café "]}, tags=["ALBUM"]).warnings
    assert "solo per maiuscole, spazi o forma Unicode" in txt(w.message)
    (w,) = cons({"ALBUM": ["A"]}, {"ALBUM": ["B"]}, tags=["ALBUM"]).warnings
    assert "valori diversi" in txt(w.message)


def test_consistency_multivalue_and_default_tags():
    (w,) = cons({"GENRE": ["a", "b"]}, {"GENRE": ["a"]}, {"GENRE": ["a", "b"]}, tags=["GENRE"]).warnings
    assert w.data["fix"]["values"] == ["a", "b"]
    res = cons({"COMPILATION": ["1"], "LABEL": ["L"]}, {"COMPILATION": ["0"], "LABEL": ["M"]})
    assert {txt(w.message).split(":")[0] for w in res.warnings} >= {"COMPILATION", "LABEL"}


# ---------------------------------------------------------------- split_feat


def feat(tags, **params):
    return run("split_feat", album(track(1, tags)), **params)


def test_feat_to_title_variants():
    for artist in ["A feat. B", "A ft. B", "A Featuring B", "A FEAT B", "A (feat. B)", "A [ft. B]", "A （feat. B）", "A, feat. B"]:
        res = feat({"ARTIST": [artist], "TITLE": ["Song"]})
        assert tags_of(res)["ARTIST"] == ["A"], artist
        assert tags_of(res)["TITLE"] == ["Song (feat. B)"], artist


def test_feat_in_words_not_matched():
    for artist in ["Defeater", "Soft.Cell", "Feather", "Feat Lover", "Left Field", "Aft. Gone"]:
        res = feat({"ARTIST": [artist], "TITLE": ["S"]})
        assert tags_of(res)["ARTIST"] == [artist], artist
        assert tags_of(res)["TITLE"] == ["S"]


def test_feat_already_in_title_not_duplicated():
    res = feat({"ARTIST": ["A feat. B"], "TITLE": ["Song (feat. B)"]})
    assert tags_of(res) == {"ARTIST": ["A"], "TITLE": ["Song (feat. B)"]}
    res = feat({"ARTIST": ["A feat. B"], "TITLE": ["Song [Ft.  b]"]})
    assert tags_of(res)["TITLE"] == ["Song [Ft.  b]"] and tags_of(res)["ARTIST"] == ["A"]
    res = feat({"ARTIST": ["A feat. B"], "TITLE": ["Song (feat. C)"]})  # different guest: leave alone
    assert tags_of(res)["ARTIST"] == ["A feat. B"] and res.warnings


def test_feat_title_missing_keeps_artist():
    res = feat({"ARTIST": ["A feat. B"]})
    assert tags_of(res) == {"ARTIST": ["A feat. B"]} and len(res.warnings) == 1


def test_feat_multiple_guests_and_casing_preserved():
    res = feat({"ARTIST": ["DJ aKira feat. mc ZED & the Girls"], "TITLE": ["t"]})
    assert tags_of(res)["ARTIST"] == ["DJ aKira"]
    assert tags_of(res)["TITLE"] == ["t (feat. mc ZED & the Girls)"]
    res = feat({"ARTIST": ["A feat. B, C and D"], "TITLE": ["t"]}, mode="to_artists")
    assert tags_of(res)["ARTIST"] == ["A"]
    assert tags_of(res)["ARTISTS"] == ["A", "B", "C", "D"]
    res = feat({"ARTIST": ["A (feat. B e C)"], "TITLE": ["t"]}, mode="to_artists")
    assert tags_of(res)["ARTISTS"] == ["A", "B", "C"] and tags_of(res)["TITLE"] == ["t"]


def test_feat_japanese_names():
    res = feat({"ARTIST": ["宇多田ヒカル feat. 椎名林檎、斉藤和義"], "TITLE": ["曲"]}, mode="to_artists")
    assert tags_of(res)["ARTIST"] == ["宇多田ヒカル"]
    assert tags_of(res)["ARTISTS"] == ["宇多田ヒカル", "椎名林檎", "斉藤和義"]
    res = feat({"ARTIST": ["ＹＯＡＳＯＢＩ （ｆｅａｔ． 幾田りら）"], "TITLE": ["曲"]})
    assert tags_of(res)["ARTIST"] == ["ＹＯＡＳＯＢＩ （ｆｅａｔ． 幾田りら）"]  # fullwidth marker: normalize first
    res = feat({"ARTIST": ["あいみょん（feat. 米津玄師）"], "TITLE": ["曲"]})
    assert tags_of(res)["ARTIST"] == ["あいみょん"] and tags_of(res)["TITLE"] == ["曲 (feat. 米津玄師)"]


def test_feat_multivalued_artist_per_value():
    res = feat({"ARTIST": ["A feat. B", "C", "D ft. B"], "TITLE": ["t"]}, mode="to_artists")
    assert tags_of(res)["ARTIST"] == ["A", "C", "D"]
    assert tags_of(res)["ARTISTS"] == ["A", "C", "D", "B"]


def test_feat_warn_mode_and_markers():
    res = feat({"ARTIST": ["A feat. B"], "TITLE": ["t"]}, mode="warn")
    assert tags_of(res) == {"ARTIST": ["A feat. B"], "TITLE": ["t"]} and len(res.warnings) == 1
    # & is off by default, on when listed
    assert tags_of(feat({"ARTIST": ["Simon & Garfunkel"], "TITLE": ["t"]}))["ARTIST"] == ["Simon & Garfunkel"]
    res = feat({"ARTIST": ["A & B"], "TITLE": ["t"]}, markers=["&"])
    assert tags_of(res)["ARTIST"] == ["A"] and tags_of(res)["TITLE"] == ["t (feat. B)"]
    res = feat({"ARTIST": ["A with B"], "TITLE": ["t"]}, markers=["with", "x", "vs."])
    assert tags_of(res)["ARTIST"] == ["A"]
    assert tags_of(feat({"ARTIST": ["A vs. B"], "TITLE": ["t"]}, markers=["vs."]))["TITLE"] == ["t (feat. B)"]
    assert tags_of(feat({"ARTIST": ["Max Richter"], "TITLE": ["t"]}, markers=["x"]))["ARTIST"] == ["Max Richter"]


def test_feat_albumartist_option():
    t = {"ARTIST": ["A feat. B"], "ALBUMARTIST": ["A feat. B"], "TITLE": ["t"]}
    assert tags_of(feat(t))["ALBUMARTIST"] == ["A feat. B"]  # off by default
    res = feat(t, include_albumartist=True, mode="to_artists")
    assert tags_of(res)["ALBUMARTIST"] == ["A"] and tags_of(res)["ALBUMARTISTS"] == ["A", "B"]
    res = feat(t, include_albumartist=True)
    assert tags_of(res)["ALBUMARTIST"] == ["A feat. B"] and tags_of(res)["ARTIST"] == ["A"]


def test_feat_idempotent_and_custom_label():
    once = feat({"ARTIST": ["A feat. B"], "TITLE": ["t"]}, title_label="ft.")
    assert tags_of(once)["TITLE"] == ["t (ft. B)"]
    twice = run("split_feat", album(once.tracks[0]), title_label="ft.")
    assert tags_of(twice) == tags_of(once)


def test_feat_no_main_artist_left():
    res = feat({"ARTIST": ["feat. B"], "TITLE": ["t"]})
    assert tags_of(res)["ARTIST"] == ["feat. B"]
