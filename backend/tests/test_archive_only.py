from __future__ import annotations

import errno
import shutil
from pathlib import Path

import pytest
from conftest import cleanup_post, hash_tree
from sqlmodel import Session, select
from test_archive import set_archive
from test_archive_rules import put_rules, rule
from test_cleanup import open_ws
from test_export import account_for_versions, plan, run_export

from flacflow.core import cleanup, cleanup_job
from flacflow.db.models import ExportItem

pytest_plugins = ("test_archive",)

EXPORTED = "Acquisti/OTOTOY/Night"
EXCLUDED = "Acquisti/Alternate/Night"
OTHER_VERSION = "Acquisti/Another/Night"


@pytest.fixture
def editions(aclient, library, settings, arch):
    source = settings.source
    for folder in (EXCLUDED, OTHER_VERSION):
        shutil.copytree(source / EXPORTED, source / folder)
    (source / EXCLUDED / "Artwork").mkdir()
    (source / EXCLUDED / "Artwork" / "booklet.pdf").write_bytes(b"booklet")
    assert set_archive(aclient, str(arch)).status_code == 200
    open_ws(aclient)
    return {a["folder_rel"]: a["id"] for a in aclient.get("/api/albums").json()}


def _export(client, aid):
    account_for_versions(client, aid)
    pl = plan(client, ("flac",), [aid])
    assert pl["ok"], pl
    run = run_export(client, pl)
    assert run["status"] == "done" and not run["totals"]["error"], run
    return f"/api/export/runs/{run['id']}/cleanup"


def _preview(client, url, aid, **options):
    r = client.post(f"{url}/archive-preview", json={"archive_only_album_ids": [aid], **options})
    assert r.status_code == 200, r.text
    return r.json()


def _choice(preview, aid, **options):
    return {"token": preview["token"], "archive_only_album_ids": [aid], **options}


@pytest.mark.parametrize("copy_only", [False, True])
def test_archive_only_uses_the_archive_rule_and_records_the_action(
    aclient, editions, settings, arch, monkeypatch, copy_only,
):
    destination = arch / "Purchases"
    assert put_rules(aclient, [rule("Acquisti/Alternate", destination, "rule_folder")]).status_code == 200
    url = _export(aclient, editions[EXPORTED])
    original = hash_tree(settings.source / EXCLUDED)
    untouched = hash_tree(settings.source / OTHER_VERSION)
    exports = hash_tree(settings.export_flac)
    default = aclient.get(url).json()
    assert set(default["album_ids"]) == {editions[EXPORTED]}
    assert set(default["archive"]["album_ids"]) == {editions[EXPORTED]}
    assert {row["album_id"] for row in default["archive"]["archive_only_candidates"]} == {
        editions[EXCLUDED], editions[OTHER_VERSION],
    }

    pv = _preview(aclient, url, editions[EXCLUDED], copy_only=copy_only)
    move = next(m for g in pv["groups"] for m in g["moves"] if m.get("archive_only"))
    assert move["from"] == EXCLUDED and move["to"] == str(destination / "Night")
    assert f"{EXCLUDED}/Artwork/booklet.pdf" in pv["extra_files"]
    assert pv["token"] != default["archive"]["token"]

    rename = cleanup.rename_exclusive

    def cross_device(src, dest, *args, **kwargs):
        if Path(src) == settings.source / EXCLUDED:
            raise OSError(errno.EXDEV, "cross-device move")
        return rename(src, dest, *args, **kwargs)

    monkeypatch.setattr(cleanup, "rename_exclusive", cross_device)
    result = cleanup_post(aclient, url, json={
        "mode": "archive", "archive": _choice(pv, editions[EXCLUDED], copy_only=copy_only),
    })
    assert result.status_code == 200, result.text
    report = result.json()
    assert report["archive_only_album_ids"] == [editions[EXCLUDED]]
    assert report["deleted"] == []
    assert {m["from"] for m in report["copied" if copy_only else "moved"] if m.get("archive_only")} == {EXCLUDED}
    assert (settings.source / EXCLUDED).exists() is copy_only
    if copy_only:
        assert hash_tree(settings.source / EXCLUDED) == original
    assert hash_tree(destination / "Night") == original
    assert hash_tree(settings.source / OTHER_VERSION) == untouched
    assert hash_tree(settings.export_flac) == exports
    history = aclient.get("/api/export-history").json()["archive"]
    assert [(m["from"], m["to"]) for m in history if m.get("archive_only")] == [(EXCLUDED, str(destination / "Night"))]
    assert all(m.get("copy_only", False) is copy_only for m in history)


def test_archive_only_is_never_included_by_the_default_cleanup(aclient, editions, settings, arch):
    url = _export(aclient, editions[EXPORTED])
    before = hash_tree(settings.source / EXCLUDED)
    r = cleanup_post(aclient, url, json={"mode": "archive"})
    assert r.status_code == 200, r.text
    assert [m["from"] for m in r.json()["moved"]] == [EXPORTED]
    assert hash_tree(settings.source / EXCLUDED) == before
    assert not (arch / EXCLUDED).exists()


def test_archive_only_requires_eligible_explicit_selection_and_review(aclient, editions, settings):
    url = _export(aclient, editions[EXPORTED])
    default = aclient.get(url).json()
    aid = editions[EXCLUDED]
    pv = _preview(aclient, url, aid)
    unrelated = editions["Acquisti/Nested/Rina/Blue"]
    before = hash_tree(settings.source)
    for body in [
        {"mode": "delete", "confirm_count": default["file_count"], "archive": _choice(pv, aid)},
        {"mode": "keep", "archive": _choice(pv, aid)},
        {"mode": "archive", "archive": {"token": "", "archive_only_album_ids": [aid]}},
        {"mode": "archive", "archive": _choice(default["archive"], aid)},
        {"mode": "archive", "archive": _choice(pv, editions[OTHER_VERSION])},
        {"mode": "archive", "archive": _choice(pv, unrelated)},
        {"mode": "archive", "archive": _choice(pv, aid, policy="overwrite")},
        {"mode": "archive", "archive": _choice(pv, aid, groups=[{"id": "default", "do_not_move": True}])},
    ]:
        r = aclient.post(url, json=body)
        assert r.status_code == 400, r.text
        assert hash_tree(settings.source) == before


@pytest.mark.parametrize("change", ["new_extra", "new_hidden_audio", "missing_export", "in_worker"])
def test_archive_only_checks_the_reviewed_folders_and_export_again(
    aclient, editions, settings, arch, monkeypatch, change,
):
    url = _export(aclient, editions[EXPORTED])
    aid = editions[EXCLUDED]
    pv = _preview(aclient, url, aid)
    if change == "new_extra":
        (settings.source / EXCLUDED / "insert.pdf").write_bytes(b"new")
    elif change == "new_hidden_audio":
        shutil.copyfile(next((settings.source / EXCLUDED).glob("*.flac")), settings.source / EXCLUDED / ".bonus.flac")
    elif change == "missing_export":
        next(settings.export_flac.rglob("*.flac")).unlink()
    else:
        execute = cleanup_job.execute_cleanup

        def remove_export_in_worker(*args, **kwargs):
            next(settings.export_flac.rglob("*.flac")).unlink()
            return execute(*args, **kwargs)

        monkeypatch.setattr(cleanup_job, "execute_cleanup", remove_export_in_worker)
    before = hash_tree(settings.source)
    r = aclient.post(url, json={"mode": "archive", "archive": _choice(pv, aid)})
    if change == "in_worker":
        assert r.status_code == 202, r.text
        aclient.app.state.cleanup.join(10)
        assert aclient.get(f"{url}/status").json()["phase"] == "error"
    else:
        assert r.status_code == 400, r.text
    assert hash_tree(settings.source) == before
    assert not (arch / EXCLUDED).exists()


def test_archive_only_ignores_partially_exported_albums(aclient, editions):
    url = _export(aclient, editions[EXPORTED])
    with Session(aclient.app.state.engine) as session:
        item = session.exec(select(ExportItem).where(ExportItem.kind == "track")).first()
        assert item is not None
        session.delete(item)
        session.commit()
    preview = aclient.get(url).json()
    assert preview["archive"]["album_ids"] == [editions[EXPORTED]]
    assert preview["archive"]["archive_only_candidates"] == []


def test_distinct_editions_are_not_archive_only_candidates(aclient, editions):
    account_for_versions(aclient)
    url = _export(aclient, editions[EXPORTED])
    assert aclient.get(url).json()["archive"]["archive_only_candidates"] == []


def test_archive_preview_reuses_only_unchanged_files_and_counts_extras(aclient, editions, settings, monkeypatch):
    url = _export(aclient, editions[EXPORTED])
    aid = editions[EXCLUDED]
    calls = []
    digest = cleanup._sha256

    def counted(path):
        calls.append(path)
        return digest(path)

    monkeypatch.setattr(cleanup, "_sha256", counted)
    initial = aclient.get(url, headers={"X-Preview-Id": "first"}).json()["archive"]
    assert len(calls) == len(set(calls)) == 8  # four sources and four verified exports
    assert len([p for p in calls if p.is_relative_to(settings.source)]) == 4
    candidate = next(a for a in initial["archive_only_candidates"] if a["album_id"] == aid)
    assert candidate["files"] == 5  # four tracks and a booklet
    body = {"archive_only_album_ids": [aid], "copy_only": True}
    headers = {"X-Preview-Base": "first"}
    preview = aclient.post(url + "/archive-preview", json=body, headers=headers).json()
    assert preview["file_count"] == initial["file_count"] + candidate["files"]
    assert sum(group["file_count"] for group in preview["groups"]) == preview["file_count"]
    assert len(calls) == 8
    output = calls[0]
    content = output.read_bytes()
    output.write_bytes(content[:-1] + bytes([content[-1] ^ 1]))
    assert aclient.post(url + "/archive-preview", json=body, headers=headers).status_code == 400
    assert calls[8:] == [output]
    before = hash_tree(settings.source)
    r = aclient.post(url, json={"mode": "archive", "archive": _choice(preview, aid, copy_only=True)})
    assert r.status_code == 400 and len(calls) >= 9
    assert hash_tree(settings.source) == before


def test_preview_stop_is_request_specific_and_does_not_change_files(aclient, editions, settings, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    url = _export(aclient, editions[EXPORTED])
    before = hash_tree(settings.source)
    started, release = threading.Event(), threading.Event()
    calls = []
    digest = cleanup._sha256

    def suspend(path):
        calls.append(path)
        started.set()
        assert release.wait(10)
        return digest(path)

    monkeypatch.setattr(cleanup, "_sha256", suspend)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(aclient.get, url, headers={"X-Preview-Id": "slow"})
        try:
            assert started.wait(10)
            status = aclient.get(url + "/preview/slow").json()
            assert status == {"phase": "outputs", "done": 0, "total": 4}
            assert not aclient.post(url + "/preview/other/stop").json()["cancelled"]
            assert aclient.post(url + "/preview/slow/stop").json()["cancelled"]
        finally:
            release.set()
        assert future.result().status_code == 409
    assert len(calls) == 1
    assert aclient.get(url + "/preview/slow").json() is None
    assert aclient.get(url).is_success
    assert hash_tree(settings.source) == before


def test_no_alternate_purchase_needs_no_export_reads_for_archive(aclient, library, settings, arch, monkeypatch):
    assert set_archive(aclient, str(arch)).is_success
    open_ws(aclient)
    aid = next(a["id"] for a in aclient.get("/api/albums").json() if a["folder_rel"] == EXPORTED)
    url = _export(aclient, aid)
    monkeypatch.setattr(cleanup, "_sha256", lambda p: pytest.fail(f"unexpected read of {p}"))
    assert aclient.post(url + "/archive-preview", json={}).json()["archive_only_candidates"] == []


def test_reopen_cleanup_reuses_quality_until_files_change(aclient, editions, monkeypatch):
    url = _export(aclient, editions[EXPORTED])
    calls = []
    digest = cleanup._sha256

    def counted(path):
        calls.append(path)
        return digest(path)

    monkeypatch.setattr(cleanup, "_sha256", counted)
    headers = {"X-Preview-Id": "reopen"}
    first = aclient.get(url, headers=headers)
    assert first.status_code == 200 and len(calls) == 8
    again = aclient.get(url, headers=headers)
    assert again.headers["X-Preview-Reused"] == "1"
    assert again.json() == first.json() and len(calls) == 8
    calls[0].write_bytes(b"changed")
    fresh = aclient.get(url, headers=headers)
    assert fresh.headers["X-Preview-Reused"] == "0"
    assert fresh.json() != first.json()
    assert len(calls) > 8
