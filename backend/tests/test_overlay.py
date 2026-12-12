from __future__ import annotations

import pytest
from sqlmodel import Session, select

from flacflow.core import overlay
from flacflow.core.overlay import TagOp
from flacflow.db.models import Changeset, Track, Workspace
from flacflow.db.session import make_engine, run_migrations


@pytest.fixture
def session(tmp_path):
    engine = make_engine(tmp_path / "t.db")
    run_migrations(engine)
    with Session(engine) as s:
        ws = Workspace(root_rel="", name="w", status="loaded")
        s.add(ws)
        s.commit()
        s.refresh(ws)
        from flacflow.db.models import Album

        al = Album(workspace_id=ws.id, folder_rel="a")
        s.add(al)
        s.commit()
        s.refresh(al)
        for i in range(3):
            tags = {"Artist": ["A"], "TITLE": [f"t{i}"]}
            s.add(
                Track(
                    workspace_id=ws.id,
                    album_id=al.id,
                    rel_path=f"a/{i}.flac",
                    size=1,
                    mtime_ns=1,
                    original_tags=tags,
                    current_tags=dict(tags),
                )
            )
        s.commit()
        yield s


def _ws(s):
    return s.exec(select(Workspace)).one()


def _tags(s):
    return [t.current_tags for t in s.exec(select(Track).order_by(Track.id)).all()]


def _ids(s):
    return [t.id for t in s.exec(select(Track).order_by(Track.id)).all()]


def test_edit_undo_redo(session):
    ws, ids = _ws(session), _ids(session)
    cs = overlay.edit_tags(
        session, ws, ids[:2], [TagOp("set", "ARTIST", ["B"]), TagOp("set", "GENRE", ["Jazz"])]
    )
    assert cs is not None and cs.seq == 1
    t = _tags(session)
    assert t[0] == {"Artist": ["B"], "TITLE": ["t0"], "GENRE": ["Jazz"]}  # spelling "Artist" kept
    assert t[2] == {"Artist": ["A"], "TITLE": ["t2"]}
    assert overlay.undo(session, ws) is not None
    assert _tags(session)[0] == {"Artist": ["A"], "TITLE": ["t0"]}
    assert not overlay.can_undo(ws) and overlay.can_redo(session, ws)
    overlay.redo(session, ws)
    assert _tags(session)[1]["GENRE"] == ["Jazz"]
    assert overlay.undo(session, ws) and overlay.undo(session, ws) is None


def test_noop_edit_creates_no_changeset(session):
    ws, ids = _ws(session), _ids(session)
    assert overlay.edit_tags(session, ws, ids, [TagOp("set", "artist", ["A"])]) is None
    assert overlay.edit_tags(session, ws, ids, [TagOp("remove", "nothing")]) is None
    assert session.exec(select(Changeset)).all() == []


def test_new_changeset_after_undo_discards_redo_tail(session):
    ws, ids = _ws(session), _ids(session)
    overlay.edit_tags(session, ws, ids, [TagOp("set", "X", ["1"])])
    overlay.edit_tags(session, ws, ids, [TagOp("set", "X", ["2"])])
    overlay.undo(session, ws)
    overlay.edit_tags(session, ws, ids, [TagOp("set", "Y", ["3"])])
    assert [c.seq for c in overlay.history(session, ws)] == [1, 2]
    assert not overlay.can_redo(session, ws)
    assert _tags(session)[0] == {"Artist": ["A"], "TITLE": ["t0"], "X": ["1"], "Y": ["3"]}


@pytest.mark.parametrize("reset", ["undo", "partial_cleanup"])
def test_contextual_undo_rejects_replaced_changeset(session, reset):
    from flacflow.core.cleanup import _forget

    ws, ids = _ws(session), _ids(session)
    first = overlay.edit_tags(session, ws, [ids[0]], [TagOp("remove", "TITLE")])
    first_revision = overlay.revision(first)
    first_id = first.id
    if reset == "undo":
        overlay.undo(session, ws, first_revision)
    else:
        _forget(session, ws, [ids[0]])

    replacement = overlay.edit_tags(session, ws, [ids[1]], [TagOp("remove", "TITLE")])
    assert replacement.seq == 1 and replacement.id == first_id
    target_revision = overlay.revision(replacement)
    session.expire_all()  # a subsequent API request rebuilds the token from persisted values
    with pytest.raises(overlay.OverlayError):
        overlay.undo(session, ws, first_revision)
    assert ws.undo_cursor == 1
    assert "TITLE" not in session.get(Track, ids[1]).current_tags
    assert overlay.undo(session, ws, target_revision)
    assert session.get(Track, ids[1]).current_tags["TITLE"] == ["t1"]


def test_restore_original_is_undoable(session):
    ws, ids = _ws(session), _ids(session)
    overlay.edit_tags(session, ws, ids, [TagOp("remove", "TITLE")])
    overlay.edit_tags(session, ws, ids, [TagOp("set", "Z", ["1"])])
    cs = overlay.restore_original(session, ws, ids[:2])
    assert cs is not None and cs.kind == "restore"
    t = _tags(session)
    assert t[0] == {"Artist": ["A"], "TITLE": ["t0"]}
    assert t[2] == {"Artist": ["A"], "Z": ["1"]}
    overlay.undo(session, ws)
    assert _tags(session)[0] == {"Artist": ["A"], "Z": ["1"]}
    # restoring an untouched set is a no-op
    overlay.restore_original(session, ws, ids)
    assert overlay.restore_original(session, ws, ids) is None


def test_rename_op_and_unknown_track(session):
    ws, ids = _ws(session), _ids(session)
    overlay.edit_tags(session, ws, ids[:1], [TagOp("rename", "title", new_key="NAME")])
    assert list(_tags(session)[0]) == ["Artist", "NAME"]
    with pytest.raises(overlay.OverlayError):
        overlay.edit_tags(session, ws, [9999], [TagOp("remove", "X")])
    with pytest.raises(overlay.OverlayError):
        overlay.edit_tags(session, ws, ids, [TagOp("rename", "X")])
