"""Template pipe functions (DESIGN 17.4)."""

from __future__ import annotations

import pytest

from flacflow.core.template import (
    SanitizeConfig,
    TemplateContext,
    TemplateError,
    initial_of,
    parse,
    render_path,
    render_text,
    validate,
)
from flacflow.i18n import render


def path(template: str, tags: dict[str, list[str]] | None = None, **kw) -> str:
    return render_path(template, TemplateContext(tags=tags or {}, **kw)).path


def text(template: str, tags: dict[str, list[str]] | None = None) -> str:
    return render_text(template, TemplateContext(tags=tags or {})).text


TAGS = {
    "ARTIST": ["The Beatles"],
    "ALBUMARTIST": [],
    "ALBUM": ["abbey road"],
    "TITLE": ["Come Together (Remastered 2009)"],
    "TRACKNUMBER": ["7"],
    "GENRE": ["Rock", "Pop"],
    "DATE": ["1969-09-26"],
}


@pytest.mark.parametrize(
    ("tpl", "expected"),
    [
        ("{artist|upper}", "THE BEATLES"),
        ("{artist|lower}", "the beatles"),
        ("{album|title}", "Abbey Road"),
        ("{artist|left:1}", "T"),
        ("{artist|left:3}", "The"),
        ("{artist|left:99}", "The Beatles"),
        ("{album|right:4}", "road"),
        ("{title|replace: (Remastered 2009):}", "Come Together"),
        ("{title|regex: \\(.*\\)$:}", "Come Together"),
        ("{title|regex:^(\\w+) (\\w+):\\2 \\1}", "Together Come (Remastered 2009)"),
        ("{track|pad:3}", "007"),
        ("{artist|initial}", "B"),
        ("{genre|first}", "Rock"),
        ("{genre}", "Rock, Pop"),
        ("{composer|default:Unknown}", "Unknown"),
        ("{artist|default:Unknown}", "The Beatles"),
    ],
)
def test_each_function(tpl, expected):
    assert path(tpl, TAGS) == expected


def test_chaining():
    assert path("{artist|initial|lower}", TAGS) == "b"
    assert path("{genre|first|upper}", TAGS) == "ROCK"
    assert path("{composer|default:unknown artist|title}", TAGS) == "Unknown Artist"
    assert path("{album|title|left:4|upper}", TAGS) == "ABBE"


def test_functions_work_in_plain_text_mode():
    assert text("{artist|upper}-{track|pad:2}", TAGS) == "THE BEATLES-07"


def test_functions_with_fallback_chain():
    # the fallback picks the value first, then the functions transform it
    assert path("{albumartist|artist|upper}", TAGS) == "THE BEATLES"
    assert path("{albumartist|artist|initial}/{album}", TAGS) == "B/abbey road"
    # a variable after a function is still a fallback when the value so far is empty
    assert path("{composer|upper|artist}", TAGS) == "The Beatles"
    assert path("{artist|upper|album}", TAGS) == "THE BEATLES"


def test_title_keeps_apostrophes():
    assert path("{t|title}", {"T": ["don't STOP me NOW"]}) == "Don't Stop Me Now"


def test_pad_only_numbers():
    assert path("{t|pad:4}", {"T": ["12"]}) == "0012"
    assert path("{t|pad:4}", {"T": ["ab"]}) == "ab"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("The Beatles", "B"),
        ("A Tribe Called Quest", "T"),
        ("An Horse", "H"),
        ("Il Divo", "D"),
        ("Lo Stato Sociale", "S"),
        ("La Rappresentante di Lista", "R"),
        ("I Cugini di Campagna", "C"),
        ("Gli Atroci", "A"),
        ("Le Orme", "O"),
        ("L'Aura", "A"),
        ("L\u2019Aura", "A"),
        ("Un Giorno", "G"),
        ("Una Notte", "N"),
        ("Uno Studio", "S"),
        ("the beatles", "B"),
        ("Theory of Everything", "T"),  # "The" is not a word here
        ("Lorde", "L"),  # "Lo" is not a word here
        ("The", "T"),  # nothing left after the article: keep it
        ("2Pac", "0-9"),
        ("1000 Forms", "0-9"),
        ("\u00c9dith Piaf", "E"),
        ("\u00d8rjan", "\u00d8"),
        ("\u0411\u0438\u0440\u044e\u0437\u043e\u0432\u0430", "\u0411"),
        ("\u5742\u672c\u9f8d\u4e00", "\u5742"),
        ("(What's the Story)", "W"),
        ("", ""),
    ],
)
def test_initial(value, expected):
    assert initial_of(value) == expected


def test_function_name_arg_case_insensitive():
    assert path("{artist|UPPER}", TAGS) == "THE BEATLES"


# ---------------------------------------------------------------- escaping


def test_escaped_colon_pipe_brace():
    assert path("{t|replace:a\\:b:X}", {"T": ["1a:b2"]}) == "1X2"
    assert path("{t|replace:a\\|b:X}", {"T": ["1a|b2"]}) == "1X2"
    assert path("{t|replace:a\\}b:X}", {"T": ["1a}b2"]}) == "1X2"
    assert path("{t|default:n/a}", {}) == "n／a"
    assert path("{t|default:a\\:b}", {}) == "a：b"  # ':' is sanitized afterwards, as for any value


def test_backslash_before_other_characters_is_kept():
    assert path("{t|regex:\\d+:#}", {"T": ["a12b"]}) == "a#b"
    assert path("{t|replace:\\\\:/}", {"T": ["a\\b"]}) == "a／b"


def test_regex_with_braces_and_question_mark():
    assert path("{t|regex:\\d\\{2\\}:#}", {"T": ["a123"]}) == "a#3"
    assert path("{t|regex:colou\\?r:X}", {"T": ["color"]}) == "X"


def test_empty_replacement_and_literal_spaces():
    assert path("{t|replace:_: }", {"T": ["a_b"]}) == "a b"
    assert path("{t|replace:a:}", {"T": ["banana"]}) == "bnn"


# ---------------------------------------------------------------- disambiguation


def test_unknown_pipe_segment_is_a_fallback_variable():
    # "composer" is not a function: fallback; "upper" in first position is a variable
    assert path("{composer|artist}", TAGS) == "The Beatles"
    assert path("{upper}", {"UPPER": ["x"]}) == "x"


def test_tag_prefix_reaches_function_named_tags():
    tags = {"TITLE": ["t"], "FIRST": ["f1", "f2"], "DEFAULT": ["d"]}
    assert path("{album|tag:first}", {**tags}) == "f1, f2"
    assert path("{tag:default|upper}", tags) == "D"
    assert path("{tag:artist}", TAGS) == "The Beatles"
    assert path("{tag:first|first}", tags) == "f1"


def test_tag_prefix_with_number_is_still_a_format():
    assert path("{tag:02}", {"TAG": ["3"]}) == "03"


def test_function_name_wins_over_tag_of_same_name_in_fallback_position():
    tags = {"ALBUM": ["x"], "UPPER": ["tag value"]}
    assert path("{album|upper}", tags) == "X"
    assert path("{album|tag:upper}", {"UPPER": ["tag value"]}) == "tag value"


def test_unknown_variables_reported_only_when_value_empty():
    r = render_path("{nope|upper}", TemplateContext(tags={}))
    assert r.unknown_vars == ["nope"]
    r = render_path("{nope|default:x}", TemplateContext(tags={}))
    assert r.unknown_vars == [] and r.empty_vars == []
    r = render_path("{composer|upper}", TemplateContext(tags={"COMPOSER": []}))
    assert r.empty_vars == ["composer"]


def test_conditions_accept_functions():
    assert path("{artist|left:1?X}-{!composer|default:z?Y}", TAGS) == "X-"


# ---------------------------------------------------------------- sanitization


def test_sanitization_after_functions():
    # the function runs on the raw value, then the table applies to the result
    assert path("{t|upper}", {"T": ["ac/dc: live"]}) == "AC／DC： LIVE"
    assert path("{t|left:3}", {"T": ["a/b/c"]}) == "a／b"
    assert path("{t|replace:x:*}/{a}", {"T": ["x"], "A": ["y"]}) == "＊/y"
    # A custom table can still remove a character inserted by a function.
    cfg = SanitizeConfig(replacements={"*": ""})
    r = render_path("{t|replace:x:*}/{a}", TemplateContext(tags={"T": ["x"], "A": ["y"]}), cfg)
    assert r.path == "y"
    assert r.sanitized_empty == ["t"]


def test_function_cannot_create_path_segments():
    r = render_path("{t|replace:x:/}", TemplateContext(tags={"T": ["axb"]}))
    assert r.segments == ["a／b"]


def test_width_after_functions():
    assert path("{t|left:2}", {"T": ["12345"]}) == "12"
    assert path("{track|pad:3}/{disc:02}", {"TRACKNUMBER": ["4"], "DISCNUMBER": ["1"]}) == "004/01"


# ---------------------------------------------------------------- errors


def _err(template: str) -> TemplateError:
    exc = validate(template)
    assert exc is not None, template
    return exc


@pytest.mark.parametrize(
    ("tpl", "code"),
    [
        ("{a|left}", "template.fn_args"),
        ("{a|left:1:2}", "template.fn_args"),
        ("{a|upper:1}", "template.fn_args"),
        ("{a|replace:x}", "template.fn_args"),
        ("{a|regex:x}", "template.fn_args"),
        ("{a|default}", "template.fn_args"),
        ("{a|default:a:b}", "template.fn_args"),
        ("{a|left:x}", "template.fn_arg_int"),
        ("{a|left:0}", "template.fn_arg_int"),
        ("{a|right:-1}", "template.fn_arg_int"),
        ("{a|pad:99}", "template.fn_arg_int"),
        ("{a|replace::x}", "template.fn_empty_arg"),
        ("{a|regex::x}", "template.fn_empty_arg"),
        ("{a|regex:(:x}", "template.regex_invalid"),
        ("{a|regex:[:x}", "template.regex_invalid"),
        ("{a|regex:(a):\\2}", "template.regex_group"),
        ("{a|regex:" + "a" * 201 + ":x}", "template.regex_too_long"),
        ("{a|}", "template.var_empty"),
        ("{a||b}", "template.var_empty"),
    ],
)
def test_errors(tpl, code):
    exc = _err(tpl)
    assert exc.message.code == code


def test_errors_are_localized():
    exc = _err("{a|left:x}")
    msg_it = render(exc.message, "it")
    msg_en = render(exc.message, "en")
    assert "non è un numero" in msg_it and "not a valid number" in msg_en
    assert "invalid regular" in render(_err("{a|regex:(:x}").message, "en")


# ---------------------------------------------------------------- regression of existing forms

LEGACY = [
    ("{album}", {"ALBUM": ["A"]}, "A"),
    ("{ALBUM}", {"album": ["A"]}, "A"),
    ("{track:02}", {"TRACKNUMBER": ["3/12"]}, "03"),
    ("{track:2}", {"TRACKNUMBER": ["3"]}, "03"),
    ("{title:02}", {"TITLE": ["abc"]}, "abc"),
    ("{albumartist|artist}", {"ARTIST": ["X"]}, "X"),
    ("{albumartist|artist}", {"ALBUMARTIST": ["Y"], "ARTIST": ["X"]}, "Y"),
    ("{albumartist|artist|composer}", {"COMPOSER": ["C"]}, "C"),
    ("{albumartist|track:03}", {"TRACKNUMBER": ["7"]}, "007"),
    ("{year}", {"DATE": ["1983-01-01"]}, "1983"),
    ("{year?[{year}] }{album}", {"DATE": ["1983"], "ALBUM": ["B"]}, "[1983] B"),
    ("{year?[{year}] }{album}", {"ALBUM": ["B"]}, "B"),
    ("{!year?undated/}{album}", {"ALBUM": ["B"]}, "undated/B"),
    ("{multidisc?Disc {disc}/}{track:02}", {"DISCNUMBER": ["2"], "TRACKNUMBER": ["1"]}, "01"),
    ("{{literal}} {album}", {"ALBUM": ["A"]}, "{literal} A"),
    ("[{album}] ({year}) - {title}", {"ALBUM": ["A"], "DATE": ["2000"], "TITLE": ["T"]}, "[A] (2000) - T"),
    ("{x?{{{album}}}}", {"X": ["1"], "ALBUM": ["A"]}, "{A}"),
    ("{genre}", {"GENRE": ["Rock", "Pop"]}, "Rock, Pop"),
]


@pytest.mark.parametrize(("tpl", "tags", "expected"), LEGACY)
def test_legacy_forms_unchanged(tpl, tags, expected):
    assert path(tpl, tags) == expected


@pytest.mark.parametrize("tpl", ["{track:ab}", "{track:123}", "{a:02|b}", "{a:1:2}"])
def test_legacy_errors_unchanged(tpl):
    assert validate(tpl) is not None


def test_parse_exposes_variable_names():
    (node,) = parse("{albumartist|artist|upper}")
    assert node.names == ("albumartist", "artist")
