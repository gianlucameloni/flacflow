from __future__ import annotations

import pytest

from flacflow.core.template import (
    SanitizeConfig,
    TemplateContext,
    TemplateError,
    album_is_multidisc,
    parse,
    render_path,
    render_text,
    sanitize_segment,
)
from flacflow.i18n import render

DESIGN = "{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}"


def ctx(tags: dict[str, list[str]] | None = None, **kw) -> TemplateContext:
    return TemplateContext(tags=tags or {}, **kw)


def path(template: str, tags=None, **kw) -> str:
    return render_path(template, ctx(tags, **kw)).path


# ---------------------------------------------------------------- DESIGN examples


def test_design_example_single_disc():
    tags = {
        "ALBUMARTIST": ["Ryuichi Sakamoto"],
        "ALBUM": ["Coda"],
        "DATE": ["1983-01-01"],
        "TRACKNUMBER": ["1"],
        "TITLE": ["Coda"],
    }
    assert path(DESIGN, tags, multidisc=False) == "Ryuichi Sakamoto/[1983] Coda/01. Coda"


def test_design_example_disc_two():
    tags = {
        "ARTIST": ["Pink Floyd"],
        "ALBUM": ["The Wall"],
        "DATE": ["1979"],
        "DISCNUMBER": ["2"],
        "TRACKNUMBER": ["1/13"],
        "TITLE": ["Hey You"],
    }
    assert path(DESIGN, tags, multidisc=True) == "Pink Floyd/[1979] The Wall/Disc 2/01. Hey You"


def test_empty_year_drops_prefix():
    tags = {"ARTIST": ["A"], "ALBUM": ["B"], "TRACKNUMBER": ["3"], "TITLE": ["T"]}
    assert path(DESIGN, tags) == "A/B/03. T"


# ---------------------------------------------------------------- variables


def test_variables_case_insensitive_and_multivalue():
    t = {"Title": ["a", "b"], "ARTIST": ["x"]}
    assert render_text("{TITLE}|{artist}", ctx(t)).text == "a, b|x"


def test_derived_variables():
    t = {
        "DATE": ["Released 2021-05-04"],
        "DISCNUMBER": ["2/3"],
        "TRACKNUMBER": ["3/12"],
    }
    c = ctx(t, multidisc=True, ext=".flac", provider="OTOTOY", samplerate=96000, bitdepth=24)
    out = render_text("{year} {disc} {disctotal} {track} {tracktotal} {ext} {provider} {samplerate} {bitdepth} {multidisc}", c)
    assert out.text == "2021 2 3 3 12 flac OTOTOY 96000 24 1"
    assert out.unknown_vars == []


def test_totals_from_tags_take_precedence():
    t = {"TRACKNUMBER": ["3/12"], "TRACKTOTAL": ["14"], "DISCTOTAL": ["2"]}
    assert render_text("{tracktotal}/{disctotal}", ctx(t)).text == "14/2"


def test_disc_falls_back_to_suggested():
    assert render_text("{disc}", ctx({}, suggested_disc=2)).text == "2"
    assert render_text("{disc}", ctx({"DISCNUMBER": ["1"]}, suggested_disc=2)).text == "1"


def test_year_fallback_year_tag_and_none():
    assert render_text("{year}", ctx({"YEAR": ["1999"]})).text == "1999"
    assert render_text("{year}", ctx({"DATE": ["n/a"]})).text == ""


def test_unknown_variable_is_empty_and_reported():
    r = render_text("a{nope}b", ctx({}))
    assert r.text == "ab" and r.unknown_vars == ["nope"]
    assert "nope" in r.empty_vars


def test_known_tag_missing_on_track_counts_as_unknown_only_when_chain_empty():
    r = render_text("{albumartist|artist}", ctx({"ARTIST": ["X"]}))
    assert r.text == "X" and r.unknown_vars == []


# ---------------------------------------------------------------- formats / fallback


@pytest.mark.parametrize(
    "tags,expected",
    [
        ({"TRACKNUMBER": ["3"]}, "03"),
        ({"TRACKNUMBER": ["3/12"]}, "03"),  # derived `track` is an int
        ({}, ""),
    ],
)
def test_track_padding(tags, expected):
    assert render_text("{track:02}", ctx(tags)).text == expected


def test_padding_non_numeric_is_as_is_and_raw_numeric_tag_pads():
    assert render_text("{tracknumber:02}", ctx({"TRACKNUMBER": ["3/12"]})).text == "3/12"
    assert render_text("{tracknumber:02}", ctx({"TRACKNUMBER": ["7"]})).text == "07"
    assert render_text("{title:03}", ctx({"TITLE": ["abc"]})).text == "abc"
    assert render_text("{track:3}", ctx({"TRACKNUMBER": ["7"]})).text == "007"


def test_fallback_first_non_empty_and_format_applies_to_chosen():
    t = {"ALBUMARTIST": ["  "], "ARTIST": ["Bob"]}
    assert render_text("{albumartist|artist}", ctx(t)).text == "Bob"
    assert render_text("{discnumber|track:02}", ctx({"TRACKNUMBER": ["5"]})).text == "05"
    assert render_text("{a|b|c}", ctx({"C": ["z"]})).text == "z"


# ---------------------------------------------------------------- conditionals


def test_conditionals_truthiness():
    assert render_text("{x?yes}", ctx({"X": ["1"]})).text == "yes"
    assert render_text("{x?yes}", ctx({"X": ["0"]})).text == ""
    assert render_text("{x?yes}", ctx({"X": [""]})).text == ""
    assert render_text("{x?yes}", ctx({})).text == ""
    assert render_text("{!x?no}", ctx({})).text == "no"
    assert render_text("{!x?no}", ctx({"X": ["a"]})).text == ""


def test_multidisc_condition():
    assert render_text("{multidisc?M}{!multidisc?S}", ctx(multidisc=True)).text == "M"
    assert render_text("{multidisc?M}{!multidisc?S}", ctx(multidisc=False)).text == "S"


def test_condition_variable_and_chain_not_reported_empty():
    r = render_text("{x?a}{!y?b}", ctx({}))
    assert r.empty_vars == []


def test_nested_conditionals():
    t = {"A": ["1"], "B": ["1"], "TITLE": ["T"]}
    tpl = "{a?[{b?<{title}>}]}"
    assert render_text(tpl, ctx(t)).text == "[<T>]"
    assert render_text(tpl, ctx({"A": ["1"]})).text == "[]"
    assert render_text(tpl, ctx({"B": ["1"]})).text == ""


def test_variables_not_evaluated_in_untaken_branch():
    r = render_text("{x?{title}}", ctx({}))
    assert r.empty_vars == []


def test_empty_variable_reported_once():
    r = render_text("{title}-{title}-{artist}", ctx({"ARTIST": ["a"]}))
    assert r.empty_vars == ["title"]


# ---------------------------------------------------------------- escapes


def test_escaped_braces():
    assert render_text("{{x}} {title}", ctx({"TITLE": ["t"]})).text == "{x} t"
    assert render_text("a{{b", ctx()).text == "a{b"


def test_escaped_braces_inside_conditional():
    assert render_text("{x?{{lit}}}", ctx({"X": ["1"]})).text == "{lit}"
    assert render_text("{x?{y?[{{z}}]}}", ctx({"X": ["1"], "Y": ["1"]})).text == "[{z}]"


def test_nested_close_with_double_brace_run():
    assert render_text("{a?{b?x}}", ctx({"A": ["1"], "B": ["1"]})).text == "x"
    assert render_text("{a?{b?x}}!", ctx({"A": ["1"], "B": ["1"]})).text == "x!"


# ---------------------------------------------------------------- errors


@pytest.mark.parametrize(
    "src,pos,code",
    [
        ("{title", 0, "template.brace_unclosed"),
        ("abc}", 3, "template.unbalanced_close"),
        ("{}", 1, "template.var_empty"),
        ("{a|}", 1, "template.var_empty"),
        ("{track:xx}", 1, "template.format_invalid"),
        ("{track:}", 1, "template.format_invalid"),
        ("{track:99999}", 1, "template.format_invalid"),
        ("{x?abc", 0, "template.cond_unclosed"),
        ("{!x}", 0, "template.negation"),
        ("{x:02?a}", 1, "template.format_cond"),
        ("{ti{tle}", 3, "template.brace_unexpected"),
        ("ok {x?{y}", 3, "template.cond_unclosed"),
    ],
)
def test_parse_errors(src, pos, code):
    with pytest.raises(TemplateError) as ei:
        parse(src)
    assert ei.value.position == pos
    assert ei.value.message["code"] == code


def test_parse_error_text_in_both_languages():
    with pytest.raises(TemplateError) as ei:
        parse("{title")
    assert render(ei.value.msg, "it") == "graffa '{' non chiusa (posizione 0)"
    assert render(ei.value.msg, "en") == "unclosed '{' (position 0)"


# ---------------------------------------------------------------- path rendering


def test_slash_in_values_never_makes_segments():
    t = {"ARTIST": ["AC/DC"], "ALBUM": ["Back/In: Black"], "TITLE": ["a\\b"]}
    r = render_path("{artist}/{album}/{title}", ctx(t))
    assert r.segments == ["AC／DC", "Back／In： Black", "a＼b"]


def test_forbidden_chars_become_fullwidth():
    t = {"TITLE": ['What*is?"this"<>|']}
    assert path("{title}", t) == "What＊is？＂this＂＜＞｜"
    assert path("{title}", {"TITLE": ["Re: Zero"]}) == "Re： Zero"


def test_literal_text_is_sanitized_too_but_slash_splits():
    assert path("a:b/c*d/{title}", {"TITLE": ["t"]}) == "a：b/c＊d/t"


def test_whitespace_and_dots():
    t = {"TITLE": ["  spaced   out.  "], "ALBUM": ["Dots..."]}
    assert render_path("{album}/{title}", ctx(t)).segments == ["Dots", "spaced out"]


def test_optional_path_cleanup_preserves_punctuation_without_allowing_relative_paths():
    cfg = SanitizeConfig(strip_trailing_dots=False, collapse_spaces=False)
    tags = {"ALBUM": ["Your Name."], "TITLE": ["  Blue  Moon. "]}
    result = render_path("../[2017] {album}/./.../.test/{title}", ctx(tags), cfg, reserve_last=5)
    assert result.segments == ["[2017] Your Name.", "_test", "Blue  Moon."]
    assert sanitize_segment("..", cfg) == ""
    assert sanitize_segment("... ", SanitizeConfig(max_bytes=2, strip_trailing_dots=False)) == ""
    assert sanitize_segment("..abc", SanitizeConfig(max_bytes=2, strip_trailing_dots=False)) == ""
    assert sanitize_segment("Blue  Moon.", SanitizeConfig(strip_trailing_dots=False)) == "Blue Moon."
    assert sanitize_segment("Blue  Moon.", SanitizeConfig(collapse_spaces=False)) == "Blue  Moon"
    assert render_path("{title}", ctx({"TITLE": [".."]}), cfg).path == "．．"
    assert cfg.signature() != SanitizeConfig().signature()


def test_dot_dot_segments_dropped():
    assert render_path("../{title}/./..", ctx({"TITLE": ["t"]})).segments == ["t"]
    assert render_path("{title}", ctx({"TITLE": [".."]}), SanitizeConfig(dots_only="")).segments == []


def test_empty_segments_dropped():
    assert render_path("{artist}//{album}/", ctx({"ALBUM": ["B"]})).segments == ["B"]
    assert render_path("/{artist}/x", ctx({})).segments == ["x"]


def test_truncation_utf8_boundary():
    title = "あ" * 200  # 600 bytes
    seg = render_path("{title}", ctx({"TITLE": [title]})).segments[0]
    assert len(seg.encode()) <= 255 and set(seg) == {"あ"}
    assert len(seg) == 85  # 85 * 3 = 255
    seg2 = render_path("{title}", ctx({"TITLE": [title]}), reserve_last=5).segments[0]
    assert len(seg2.encode()) <= 250
    seg3 = render_path("{title}", ctx({"TITLE": ["é" * 300]})).segments[0]
    assert len(seg3.encode()) <= 255


def test_truncation_only_affects_last_segment_reserve():
    r = render_path("{album}/{title}", ctx({"ALBUM": ["a" * 300], "TITLE": ["b" * 300]}), reserve_last=4)
    assert len(r.segments[0]) == 255 and len(r.segments[1]) == 251


def test_japanese_unicode_titles():
    t = {"ARTIST": ["坂本龍一"], "ALBUM": ["async"], "DATE": ["2017"], "TRACKNUMBER": ["1"], "TITLE": ["andata／ア"]}
    assert path(DESIGN, t) == "坂本龍一/[2017] async/01. andata／ア"


def test_control_chars_removed():
    assert path("{title}", {"TITLE": ["a\x00b\x07c\n d"]}) == "abc d"


def test_custom_replacement_table():
    cfg = SanitizeConfig(replacements={":": "_", "/": "_"})
    assert render_path("{title}", ctx({"TITLE": ["a:b/c?"]}), cfg).path == "a_b_c?"


def test_empty_vars_reported_in_path_mode():
    r = render_path("{artist}/{title}", ctx({"ARTIST": ["A"]}))
    assert r.empty_vars == ["title"] and r.segments == ["A"]


def test_sanitize_segment_helper():
    assert sanitize_segment("  a/b:c.  ") == "a／b：c"


def test_text_mode_does_not_sanitize():
    assert render_text("{a}/{b}", ctx({"A": ["x:y"], "B": ["z"]})).text == "x:y/z"


# ---------------------------------------------------------------- multidisc


def test_album_is_multidisc():
    assert not album_is_multidisc([({"DISCNUMBER": ["1"]}, None), ({"DISCNUMBER": ["1"]}, None)])
    assert album_is_multidisc([({"DISCNUMBER": ["1"]}, None), ({"DISCNUMBER": ["2"]}, None)])
    assert album_is_multidisc([({"DISCTOTAL": ["2"]}, None)])
    assert album_is_multidisc([({"DISCNUMBER": ["1/2"]}, None)])
    assert album_is_multidisc([({}, 1), ({}, 2)])
    assert not album_is_multidisc([({}, None), ({}, None)])
    assert not album_is_multidisc([({"DISCTOTAL": ["1"]}, None)])


def test_dots_only_rule_is_scoped_to_variables():
    for value, expected in [(".", "．"), ("..", "．．"), ("...", "．．．"), ("A.B", "A.B"), ("A.", "A")]:
        result = render_path("album/{title}", ctx({"TITLE": [value]}))
        assert result.path == f"album/{expected}"
    dots = ctx({"TITLE": ["..."]})
    assert render_path("../{title}", dots).path == "．．．"
    assert render_path("{title}", dots, SanitizeConfig(replacements={".": "-"})).path == "---"
    assert render_path("{title}", dots, SanitizeConfig(dots_only=".")).sanitized_empty == ["title"]
    removed = SanitizeConfig(dots_only="·", replacements={"·": ""})
    assert render_path("01. {title}", dots, removed).sanitized_empty == ["title"]
