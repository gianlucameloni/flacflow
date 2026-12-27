from __future__ import annotations

import errno
import os
import shutil
from pathlib import Path

import pytest
from alembic import command
from conftest import cleanup_post, hash_tree, txt
from sqlalchemy import text
from sqlmodel import Session, select
from test_archive import set_archive
from test_archive_rules import seed_conflict
from test_cleanup import export, open_ws, tree

from flacflow.core import cleanup
from flacflow.db.models import ArchiveMove, ExportItem
from flacflow.db.session import alembic_config, make_engine, run_migrations

pytest_plugins = ("test_archive",)

NIGHT = "Acquisti/OTOTOY/Night"
FIRST = "1_01_T11.flac"


def _preview(client, url, **options):
    response = client.post(f"{url}/archive-preview", json={"copy_only": True, **options})
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["copy_only"] is True
    return preview


def _archive(client, url, preview, **options):
    return cleanup_post(client, url, json={
        "mode": "archive",
        "archive": {"token": preview["token"], "copy_only": True, **options},
    })


def test_archive_copy_preserves_album_extras_and_source_parents(aclient, library, settings, arch, monkeypatch):
    set_archive(aclient, str(arch))
    folder = settings.source / NIGHT
    (folder / "Artwork" / "Empty").mkdir(parents=True)
    (folder / "Artwork" / "booklet.pdf").write_bytes(b"booklet")
    open_ws(aclient, NIGHT)
    run = export(aclient)
    url = f"/api/export/runs/{run['id']}/cleanup"
    before = hash_tree(settings.source)
    parent_stats = {path: path.stat().st_mtime_ns for path in (folder, *folder.parents) if path.is_relative_to(settings.source)}
    preview = _preview(aclient, url)
    assert f"{NIGHT}/Artwork/booklet.pdf" in preview["extra_files"]
    phases = []
    say = aclient.app.state.cleanup.say

    def track_phases(**fields):
        if "phase" in fields:
            phases.append(fields["phase"])
        say(**fields)

    monkeypatch.setattr(aclient.app.state.cleanup, "say", track_phases)
    response = _archive(aclient, url, preview)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["errors"] == [] and report["moved"] == []
    assert report["copy_only"] is True and report["workspace_closed"] is True
    assert report["tracks"] == 4 and [m["from"] for m in report["copied"]] == [NIGHT]
    assert hash_tree(settings.source) == before
    assert {path: path.stat().st_mtime_ns for path in parent_stats} == parent_stats
    assert hash_tree(arch / NIGHT) == hash_tree(folder)
    assert phases == ["processing", "copying", "finalizing"]
    assert aclient.get(f"{url}/status").json()["copy_only"] is True
    history = aclient.get("/api/export-history").json()["archive"]
    assert [(row["from"], row["copy_only"]) for row in history] == [(NIGHT, True)]


def test_archive_copy_and_move_previews_cannot_authorize_each_other(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    url = f"/api/export/runs/{run['id']}/cleanup"
    move = aclient.get(url).json()["archive"]
    copy = _preview(aclient, url)
    assert move["copy_only"] is False
    assert copy["token"] != move["token"]
    before = hash_tree(settings.source)
    for choice in [
        {"token": copy["token"]},
        {"token": copy["token"], "copy_only": False},
        {"token": move["token"], "copy_only": True},
        {"token": "", "copy_only": True},
    ]:
        response = aclient.post(url, json={"mode": "archive", "archive": choice})
        assert response.status_code == 400, response.text
        assert response.json(raw=True)["detail"]["code"] == "cleanup.archive_stale"
        assert hash_tree(settings.source) == before
        assert tree(arch) == set()


@pytest.mark.parametrize("policy", ["skip", "overwrite", "keep_both"])
def test_merge_archive_copy_respects_conflict_policy(aclient, library, settings, arch, policy):
    set_archive(aclient, str(arch))
    dest = seed_conflict(arch)
    if policy == "overwrite":
        # A destination hard link to a source file must be replaced as a directory entry.
        original_link_target = settings.source / "Acquisti/notes.txt"
        original_link_target.write_bytes(b"mine")
        (dest / FIRST).unlink()
        os.link(original_link_target, dest / FIRST)
    open_ws(aclient)
    run = export(aclient, ["Night"])
    url = f"/api/export/runs/{run['id']}/cleanup"
    preview = _preview(aclient, url)
    assert preview["conflict_count"] == 1
    before = hash_tree(settings.source)
    original = (settings.source / NIGHT / FIRST).read_bytes()
    if policy == "overwrite":
        denied = _archive(aclient, url, preview, policy=policy)
        assert denied.status_code == 400 and (dest / FIRST).read_bytes() == b"mine"
    response = _archive(aclient, url, preview, policy=policy, confirm_overwrite=policy == "overwrite")
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["errors"] == [] and report["moved"] == []
    assert hash_tree(settings.source) == before
    assert (dest / "other.txt").read_text() == "keep me"
    assert (report["skipped_count"], report["overwritten_count"], report["renamed_count"]) == (
        int(policy == "skip"), int(policy == "overwrite"), int(policy == "keep_both"),
    )
    assert (dest / FIRST).read_bytes() == (original if policy == "overwrite" else b"mine")
    if policy == "keep_both":
        assert (dest / "1_01_T11 (2).flac").read_bytes() == original
    albums = aclient.get("/api/albums").json()
    assert any(a["name"] == "Night" for a in albums) == (policy == "skip")
    assert report["tracks"] == report["copied"][0]["files"] == (3 if policy == "skip" else 4)
    assert aclient.get(f"/api/export/runs/{run['id']}").json()["cleanup"]["copied"] == report["copied"]
    assert not list(dest.glob("*.tmp"))


def test_archive_copy_requires_explicit_opt_in_for_unverified_exports(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    url = f"/api/export/runs/{run['id']}/cleanup"
    with Session(aclient.app.state.engine) as session:
        item = session.exec(select(ExportItem).where(ExportItem.kind == "track")).first()
        assert item is not None
        item.status = "skipped"
        (Path(item.base_path) / item.path).write_bytes(b"existing destination")
        session.add(item)
        session.commit()
    before = hash_tree(settings.source)
    assert _preview(aclient, url)["album_ids"] == []
    preview = _preview(aclient, url, include_unverified=True)
    assert len(preview["album_ids"]) == 1
    response = _archive(aclient, url, preview)
    assert response.status_code == 400
    assert tree(arch) == set() and hash_tree(settings.source) == before
    response = cleanup_post(aclient, url, json={
        "mode": "archive", "include_unverified": True, "archive": {"token": preview["token"], "copy_only": True},
    })
    assert response.status_code == 200 and response.json()["tracks"] == 4
    assert hash_tree(settings.source) == before
    assert hash_tree(arch / NIGHT) == hash_tree(settings.source / NIGHT)


def test_archive_copy_does_not_overwrite_unconfirmed_late_conflicts(aclient, library, settings, arch, monkeypatch):
    set_archive(aclient, str(arch))
    open_ws(aclient, NIGHT)
    run = export(aclient)
    url = f"/api/export/runs/{run['id']}/cleanup"
    preview = _preview(aclient, url)
    assert preview["conflict_count"] == 0
    before = hash_tree(settings.source)
    archive_one = cleanup._archive_one

    def create_conflict(src, dest, *args, **kwargs):
        dest.mkdir(parents=True)
        (dest / FIRST).write_bytes(b"late arrival")
        return archive_one(src, dest, *args, **kwargs)

    monkeypatch.setattr(cleanup, "_archive_one", create_conflict)
    response = _archive(aclient, url, preview, policy="overwrite")
    assert response.status_code == 200, response.text
    assert response.json()["skipped_count"] == 1
    assert response.json()["tracks"] == 3
    assert (arch / NIGHT / FIRST).read_bytes() == b"late arrival"
    assert hash_tree(settings.source) == before


def test_archive_copy_rolls_back_a_corrupted_extra(aclient, library, settings, arch, monkeypatch):
    set_archive(aclient, str(arch))
    open_ws(aclient, NIGHT)
    run = export(aclient)
    url = f"/api/export/runs/{run['id']}/cleanup"
    (settings.source / NIGHT / "booklet.pdf").write_bytes(b"booklet")
    preview = _preview(aclient, url)
    before = hash_tree(settings.source)
    copyfileobj = shutil.copyfileobj

    def corrupt_extra(source, target, length=0):
        if Path(source.name).name == "booklet.pdf":
            target.write(b"corrupt")
        else:
            copyfileobj(source, target, length)

    monkeypatch.setattr(cleanup.shutil, "copyfileobj", corrupt_extra)
    response = _archive(aclient, url, preview)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["copied"] == [] and report["tracks"] == 0
    assert report["failed"][0]["from"] == NIGHT
    assert "sha256" in report["failed"][0]["reason"]
    assert hash_tree(settings.source) == before
    assert tree(arch) == set()
    assert aclient.get("/api/export-history").json()["archive"] == []


def test_archive_copy_merge_keeps_verified_files_if_a_later_copy_fails(aclient, library, settings, arch, monkeypatch):
    set_archive(aclient, str(arch))
    dest = arch / NIGHT
    dest.mkdir(parents=True)
    open_ws(aclient, NIGHT)
    run = export(aclient)
    url = f"/api/export/runs/{run['id']}/cleanup"
    preview = _preview(aclient, url)
    before = hash_tree(settings.source)
    copyfileobj = shutil.copyfileobj
    first, second, *_ = sorted((settings.source / NIGHT).glob("*.flac"))

    def fail_second(source, target, length=0):
        if Path(source.name) == second:
            target.write(b"partial")
            raise OSError(errno.ENOSPC, "No space left")
        copyfileobj(source, target, length)

    monkeypatch.setattr(cleanup.shutil, "copyfileobj", fail_second)
    response = _archive(aclient, url, preview)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["tracks"] == 1 and report["copied"][0]["files"] == 1
    assert "1 file copiato" in txt(report["failed"][0]["reason"])
    assert list(dest.iterdir()) == [dest / first.name]
    assert (dest / first.name).read_bytes() == first.read_bytes()
    assert hash_tree(settings.source) == before
    assert aclient.get("/api/albums").json()[0]["name"] == "Night"


def test_archive_copy_migration_preserves_move_history(tmp_path):
    engine = make_engine(tmp_path / "test.sqlite")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    command.upgrade(cfg, "0035")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO archivemove (moved_at, src_rel) VALUES ('2024-01-01', 'Music/Album')"))
    run_migrations(engine)
    with Session(engine) as session:
        assert (move := session.get(ArchiveMove, 1)) is not None
        assert move.src_rel == "Music/Album" and move.copy_only is False
    command.downgrade(cfg, "0035")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT src_rel FROM archivemove")).scalar_one() == "Music/Album"
