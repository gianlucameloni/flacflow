import pytest

from flacflow.core.paths import UnsafePathError, resolve_inside


def test_rejects_traversal_and_absolute(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    for bad in ("..", "../x", "a/../../x", "/etc", "a/..", "\x00"):
        with pytest.raises(UnsafePathError):
            resolve_inside(root, bad)
    assert resolve_inside(root, "") == root.resolve()


def test_rejects_symlink_escape(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "link").symlink_to(outside)
    with pytest.raises(UnsafePathError):
        resolve_inside(root, "link")
    (root / "ok").mkdir()
    assert resolve_inside(root, "ok").name == "ok"
