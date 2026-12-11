"""The comparator of the validate mode (DESIGN 18.19): tables of cases per tag. A warning engine: it must stay silent
when in doubt, so most of the cases below are about NOT flagging."""

from __future__ import annotations

import pytest

from flacflow.core import tag_compare as tc


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Night", "night"), ("Beyoncé", "Beyonce"), ("Sigur Rós", "SIGUR ROS"), ("Yuki & Bob", "Yuki and Bob"),
        ("Yuki feat. Bob", "Yuki"), ("Yuki ft Bob", "Yuki"), ("Yuki (featuring Bob)", "Yuki"),
        ("Night (Deluxe Edition)", "Night"), ("Night [2011 Remaster]", "Night"), ("Night - Remastered 2011", "Night"),
        ("Night (Remastered) (2020)", "Night"), ("The Beatles", "Beatles"), ("AC/DC", "AC DC"), ("ＮＩＧＨＴ", "Night"),
        ("  Moon   Records ", "moon records"), ("Rock'n'Roll", "Rock n Roll"),
    ],
)
def test_fold_equal(a, b):
    assert tc.fold(a) == tc.fold(b)


@pytest.mark.parametrize(("a", "b"), [("Night", "Day"), ("Yuki", "Yuko"), ("Night 2", "Night"), ("Night (Live)", "Night")])
def test_fold_different(a, b):
    assert tc.fold(a) != tc.fold(b)


def d(tag, current, remote, precision="year", original=()):
    out = tc.compare(tag, current, remote, precision, frozenset(original))
    return None if out is None else (out.reason, out.severity)


@pytest.mark.parametrize(
    ("current", "remote", "original", "expected"),
    [
        (["2020"], "2020-05-01", (), None),  # year vs full date: years
        (["2020-05-01"], "2020", (), None),
        (["2020-05"], "2020-11-30", (), None),
        (["2015"], "2020-05-01", (), ("year_differs", "warn")),
        (["2019"], "2020", (), ("year_differs", "info")),  # off by one year: an info
        (["2015"], "2020", (2015,), None),  # a reissue: the local DATE is the album's original year
        (["2020"], "2020", (2015,), None),
        (["2015"], "2020", (2012,), ("year_differs", "warn")),
        ([""], "2020", (), None),  # nothing present: not a difference (that is the fill's job)
        ([], "2020", (), None),
        (["2015"], "", (), None),  # remote missing: never flagged
        (["2015"], "soon", (), None),  # remote unusable
        (["not a date"], "2020", (), None),  # local unreadable: nothing to judge
    ],
)
def test_date(current, remote, original, expected):
    assert d("DATE", current, remote, "year", original) == expected


@pytest.mark.parametrize(
    ("current", "remote", "expected"),
    [
        (["2019-12-24"], "2019-12-24", None), (["2019"], "2019-12-24", None), (["2019-12"], "2019-06-01", None),
        (["2018"], "2019-12-24", ("year_differs", "info")), (["2010"], "2019-12-24", ("year_differs", "warn")),
        ([], "2019", None), (["2010"], "", None),
    ],
)
def test_originaldate_compares_years_exactly(current, remote, expected):
    assert d("ORIGINALDATE", current, remote) == expected


@pytest.mark.parametrize(
    ("current", "remote", "expected"),
    [(["12"], "12", None), (["012"], "12", None), (["10"], "12", ("count_differs", "warn")), ([""], "12", None), (["x"], "12", None)],
)
def test_totals_are_numbers(current, remote, expected):
    assert d("TRACKTOTAL", current, remote) == expected
    assert d("DISCTOTAL", current, remote) == expected


@pytest.mark.parametrize(
    ("current", "remote", "expected"),
    [
        (["Yuki"], "yuki", None), (["Sigur Rós"], "Sigur Ros", None), (["Yuki feat. Bob"], "Yuki", None),
        (["Yuki & Bob"], "Yuki and Bob", None), (["Yuki", "Bob"], "Yuki & Bob", None),  # multi value: any, or joined
        (["The Beatles"], "Beatles", None), (["Various Artists"], "Various Artists", None),
        (["Yuki"], "Bob", ("value_differs", "info")), (["Yuki", "Bob"], "Carl", ("value_differs", "info")),
        ([""], "Yuki", None), (["Yuki"], "", None),
    ],
)
def test_albumartist_is_folded_text(current, remote, expected):
    assert d("ALBUMARTIST", current, remote) == expected


@pytest.mark.parametrize(
    ("current", "remote", "expected"),
    [
        (["Moon Records"], "Moon", None), (["Moon"], "Moon Records", None), (["MOON RECORDS LTD"], "moon records", None),
        (["Sony Music"], "Sony Music Entertainment", None), (["Moon Records"], "Sun Records", ("value_differs", "info")),
        ([""], "Moon", None), (["Moon"], "", None),
    ],
)
def test_label_is_folded_text_without_company_words(current, remote, expected):
    assert d("LABEL", current, remote) == expected


@pytest.mark.parametrize("tag", ["GENRE", "TITLE", "ARTIST", "ALBUM", "COMMENT", "BARCODE", "LABELX"])
def test_genre_and_names_are_never_compared(tag):
    assert d(tag, ["Rock"], "Pop") is None
    assert d(tag, ["Night"], "Day") is None
    assert tag not in tc.COMPARED


def test_the_date_follows_the_precision_of_the_remote_value():
    assert d("DATE", ["2020-05-01"], "2020-05-01", "full") is None
    assert d("DATE", ["2020"], "2020-05-01", "full") is None  # still equal at the coarser precision
    assert d("DATE", ["2020"], "2021-05-01", "keep") == ("year_differs", "info")


@pytest.mark.parametrize("tag", ["ALBUMARTIST", "LABEL"])
def test_a_script_mismatch_is_never_a_difference(tag):
    assert d(tag, ["ユキ"], "Yuki") is None  # CJK local, Latin remote
    assert d(tag, ["Yuki"], "ユキ") is None  # and the other way round
    assert d(tag, ["Юки"], "Yuki") is None


def test_the_intl_value_counts_as_equal():
    c = tc.compare
    assert c("ALBUMARTIST", ["ユキ"], "Yuki", "year", frozenset(), ["Yuki"]) is None
    assert c("ALBUMARTIST", ["ユキ"], "Bob", "year", frozenset(), ["Yuki"]) is None  # script mismatch still silent
    assert c("ALBUMARTIST", ["Yuki"], "yuki", "year", frozenset(), ["Yuko"]) is None
    assert c("LABEL", ["Moon"], "Sun", "year", frozenset(), ["Moon"]) is not None  # not the remote: still a row


def test_latin_vs_a_different_latin_name_is_an_info_row():
    assert d("ALBUMARTIST", ["Yuki"], "Bob") == ("value_differs", "info")
