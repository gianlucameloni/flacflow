"""Archive / reference / export roots by convention (DESIGN 12.8): a volume mounted on /archive, /reference or /export
is used when the matching variable is empty; an explicit variable always wins."""

from __future__ import annotations

from pathlib import Path

import pytest

from flacflow import settings as st
from flacflow.settings import Settings, _unescape_mountinfo


@pytest.fixture
def mounted(monkeypatch):
    """Declare which container paths are mount points."""

    def _set(*paths: str) -> None:
        monkeypatch.setattr(st, "mount_points", lambda: frozenset(paths))

    _set()
    return _set


def make(tmp_path: Path, **kw) -> Settings:
    return Settings(source=tmp_path / "s", export_flac=tmp_path / "f", export_mp3=tmp_path / "m", config=tmp_path / "c", **kw)


def test_nothing_mounted_means_nothing(tmp_path, mounted):
    s = make(tmp_path)
    assert s.archive_root_paths == [] and s.reference_root_paths == []
    assert s.allowed_roots == [tmp_path / "f", tmp_path / "m"]  # the legacy two volumes


def test_a_mounted_archive_and_reference_are_picked_up(tmp_path, mounted):
    mounted("/archive", "/reference")
    s = make(tmp_path)
    assert s.archive_root_paths == [Path("/archive")] and s.reference_root_paths == [Path("/reference")]


def test_a_volume_on_export_is_the_single_root_unless_the_variable_says_otherwise(tmp_path, mounted):
    mounted("/export")
    assert make(tmp_path).allowed_roots == [Path("/export")]
    assert make(tmp_path, export_roots="/elsewhere").allowed_roots == [Path("/elsewhere")]


def test_an_explicit_variable_wins_and_an_empty_one_means_the_convention(tmp_path, mounted):
    mounted("/archive")
    assert make(tmp_path, archive_roots="/other").archive_root_paths == [Path("/other")]
    assert make(tmp_path, archive_roots="").archive_root_paths == [Path("/archive")]  # a compose `${VAR}` left empty
    assert make(tmp_path, archive_roots="  ").archive_root_paths == [Path("/archive")]


def test_roots_for_uses_the_conventions(tmp_path, mounted):
    mounted("/archive", "/reference")
    s = make(tmp_path)
    assert s.roots_for("archive") == [Path("/archive")] and s.roots_for("reference") == [Path("/reference")]


def test_mountinfo_octal_escapes():
    assert _unescape_mountinfo("/mnt/My\\040Music") == "/mnt/My Music"
    assert _unescape_mountinfo("/plain") == "/plain"


def test_is_mounted_falls_back_to_ismount_without_proc(monkeypatch, tmp_path):
    monkeypatch.setattr(st, "mount_points", lambda: frozenset())
    assert st.is_mounted(tmp_path) is False  # a plain folder
    monkeypatch.setattr(st.os.path, "ismount", lambda p: True)
    assert st.is_mounted(tmp_path) is True
