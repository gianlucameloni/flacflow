import re

from flacflow.core.scan import disc_number, scan_tree
from flacflow.settings import DEFAULT_DISC_REGEX


def test_disc_regex():
    rx = re.compile(DEFAULT_DISC_REGEX, re.IGNORECASE)
    cases = {"CD1": 1, "CD 2": 2, "Disc 2": 2, "disk 02": 2, "Disc 1 - Title": 1, "cd-3": 3}
    for name, n in cases.items():
        assert disc_number(name, rx) == n, name
    for name in ("Discography", "Artwork", "Bonus", "CD", "Blue"):
        assert disc_number(name, rx) is None, name


def test_grouping(library):
    albums = scan_tree(library, DEFAULT_DISC_REGEX)
    by_name = {a.folder.name: a for a in albums}
    assert set(by_name) == {"Night", "Live", "Blue"}
    assert len(by_name["Night"].tracks) == 4  # OTOTOY multi-disc in one folder = 1 album
    live = by_name["Live"]  # CD1/CD2 = discs of ONE album
    assert len(live.tracks) == 6
    assert {t.disc_folder for t in live.tracks} == {"CD1", "CD2"}
    assert {t.suggested_disc for t in live.tracks} == {1, 2}
    blue = by_name["Blue"]
    assert len(blue.tracks) == 1  # ._ junk ignored
    assert blue.cover_file is not None and blue.cover_file.name == "cover.jpg"
    assert by_name["Night"].cover_file is None


def test_scan_ignores_symlink_escape(tmp_path, library):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.flac").write_bytes(b"fLaC")
    (library / "evil").symlink_to(outside)
    albums = scan_tree(library, DEFAULT_DISC_REGEX)
    assert all(a.folder.name != "outside" for a in albums)
    assert sum(len(a.tracks) for a in albums) == 11


def test_workspace_root_is_album_and_disc_parent(library):
    albums = scan_tree(library / "Qobuz" / "Live", DEFAULT_DISC_REGEX)
    assert len(albums) == 1 and len(albums[0].tracks) == 6
    albums = scan_tree(library / "Qobuz" / "Live" / "CD1", DEFAULT_DISC_REGEX)
    assert len(albums) == 1 and len(albums[0].tracks) == 3
