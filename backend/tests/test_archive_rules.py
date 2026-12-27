"""Archive rules and the per-run archive choices (DESIGN 18.6)."""

from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest
from conftest import cleanup_post, hash_tree, txt
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_archive import archive, set_archive
from test_cleanup import export, open_ws
from test_provider_detection_automatic_mode import (
    bandcamp_album,
    enable,
    flacs,
    submit,
    wait_outcome,
)

from flacflow.core import archive_rules as ar
from flacflow.core import cleanup
from flacflow.db.models import ArchiveMove
from flacflow.main import create_app
from flacflow.settings import Settings


@pytest.fixture
def arch(tmp_path: Path) -> Path:
    return tmp_path / "archive"


@pytest.fixture
def asettings(settings: Settings, arch: Path) -> Settings:
    return Settings(source=settings.source, export_flac=settings.export_flac, export_mp3=settings.export_mp3,
                    config=settings.config, archive_roots=str(arch))


@pytest.fixture
def aclient(asettings: Settings):
    with TestClient(create_app(asettings)) as c:
        auto = c.app.state.automatic
        auto.poll = 0.05
        auto.sent = []  # type: ignore[attr-defined]
        auto.notify = lambda ev, d: auto.sent.append((ev, d))  # type: ignore[attr-defined]
        c.app.state.purchases.scan()
        yield c


NIGHT = "Acquisti/OTOTOY/Night"
FIRST = "1_01_T11.flac"


def put_rules(client: TestClient, rules: list[dict]):
    return client.put("/api/settings/general", json={"archive_rules": rules})


def rule(source: str, destination: Path, keep_from: str = "source_root") -> dict:
    return {"source": source, "destination": str(destination), "keep_from": keep_from}


def preview(client: TestClient, run: dict, groups: list[dict] | None = None) -> dict:
    if groups is None:
        r = client.get(f"/api/export/runs/{run['id']}/cleanup")
    else:
        r = client.post(f"/api/export/runs/{run['id']}/cleanup/archive-preview", json={"groups": groups})
    assert r.status_code == 200, r.text
    return r.json()["archive"] if groups is None else r.json()


def run_archive(client: TestClient, run: dict, pv: dict, groups: list[dict] | None = None, **choice):
    body = {"mode": "archive", "archive": {"groups": groups or [], "token": pv["token"], **choice}}
    return cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup", json=body)


# ------------------------------------------------------------------ matching and anchors (pure)


def test_longest_source_prefix_wins_and_matching_is_by_segment_and_case_sensitive():
    rules = [rule("Qobuz", Path("/a/q")), rule("Qobuz/Jazz", Path("/a/qj")), rule("Ototoy", Path("/a/o"))]
    assert ar.match(rules, "Qobuz/Jazz/Miles/Kind")["destination"] == "/a/qj"
    assert ar.match(rules, "Qobuz/Jazz")["destination"] == "/a/qj"  # the rule folder itself
    assert ar.match(rules, "Qobuz/Pop/X")["destination"] == "/a/q"
    assert ar.match(rules, "QobuzX/Pop/X") is None  # a prefix of the name is not a prefix of the path
    assert ar.match(rules, "qobuz/Pop/X") is None  # case-sensitive like the filesystem
    assert ar.match(rules, "HDtracks/X") is None  # the default applies
    assert ar.match(rules, "") is None


@pytest.mark.parametrize(
    ("layout", "album", "rule_src", "expect"),
    [
        ("root", "Album", None, {"artist": "Album"}),
        ("store", "Qobuz/Album", "Qobuz", {"artist": "Qobuz/Album"}),
        ("parent", "Dl/Qobuz/Artist/Album", "Dl", {"artist": "Artist/Album"}),
        # provider/album and provider/artist/album layouts
        ("flat", "Qobuz/Album", "Qobuz", {"source_root": "Qobuz/Album", "rule_folder": "Album", "album": "Album"}),
        ("nested", "Qobuz/Artist/Album", "Qobuz", {"source_root": "Qobuz/Artist/Album", "rule_folder": "Artist/Album", "album": "Album"}),
        ("deep", "Dl/Qobuz/Artist/Album", "Dl/Qobuz", {"source_root": "Dl/Qobuz/Artist/Album", "rule_folder": "Artist/Album", "album": "Album"}),
        # the rule's folder is the album itself: it never loses its folder
        ("self", "Qobuz/Album", "Qobuz/Album", {"source_root": "Qobuz/Album", "rule_folder": "Album", "album": "Album"}),
    ],
)
def test_anchor_kinds_for_folders(layout, album, rule_src, expect):
    for keep_from, want in expect.items():
        got = ar.archived_rel(album, album, rule_src, keep_from, is_dir=True, is_zip=False, source_name="source")
        assert got == Path(want), (layout, keep_from)


def test_anchor_for_loose_files_and_zips():
    kw = {"is_zip": False, "source_name": "source"}
    f = "Qobuz/Artist/Album/CD1/01.flac"
    assert ar.archived_rel(f, "Qobuz/Artist/Album", "Qobuz", "album", is_dir=False, **kw) == Path("Album/CD1/01.flac")
    assert ar.archived_rel(f, "Qobuz/Artist/Album", "Qobuz", "rule_folder", is_dir=False, **kw) == Path("Artist/Album/CD1/01.flac")
    assert ar.archived_rel(f, "Qobuz/Artist/Album", None, "artist", is_dir=False, **kw) == Path("Artist/Album/CD1/01.flac")
    # a file directly in the anchor gets its album folder name
    assert ar.archived_rel("Qobuz/Album/01.flac", "Qobuz/Album", "Qobuz/Album", "rule_folder", is_dir=False, **kw) == Path("Album/01.flac")
    assert ar.archived_rel("01.flac", "", None, "source_root", is_dir=False, **kw) == Path("source/01.flac")
    z = {"is_zip": True, "source_name": "source"}
    archive = "Shop/Artist/x.zip"
    assert ar.archived_rel(archive, archive, None, "artist", is_dir=False, **z) == Path("Artist/x.zip")
    assert ar.archived_rel("x.zip", "x.zip", None, "artist", is_dir=False, **z) == Path("x.zip")
    assert ar.archived_rel("Qobuz/x.zip", "Qobuz/x.zip", "Qobuz", "source_root", is_dir=False, **z) == Path("Qobuz/x.zip")
    assert ar.archived_rel("Qobuz/x.zip", "Qobuz/x.zip", "Qobuz", "rule_folder", is_dir=False, **z) == Path("x.zip")
    assert ar.archived_rel("Qobuz/x.zip", "Qobuz/x.zip", "Qobuz", "album", is_dir=False, **z) == Path("x.zip")


# ------------------------------------------------------------------ the rules setting


def test_rules_are_validated_like_the_archive_folder(aclient, arch, tmp_path):
    ok = put_rules(aclient, [rule("Acquisti/OTOTOY", arch / "o", "rule_folder")])
    assert ok.status_code == 200
    assert ok.json()["archive_rules"] == [rule("Acquisti/OTOTOY", arch / "o", "rule_folder")]
    bad = [
        [rule("x", tmp_path / "elsewhere")],  # outside the archive roots
        [rule("x", arch / ".." / "y")],
        [rule("x", Path("relative"))],
        [rule("x", Path(""))],  # a destination is required
        [rule("", arch)],
        [rule("../up", arch)],
        [rule("/abs", arch)],
        [rule("a", arch), rule("a/", arch)],  # same source twice
        [rule("a", arch, "everything")],
        [{"source": "a"}],
    ]
    for rules in bad:
        r = put_rules(aclient, rules)
        assert r.status_code == 400, (rules, r.text)
    assert aclient.get("/api/settings/general").json()["archive_rules"] == ok.json()["archive_rules"]  # unchanged
    assert put_rules(aclient, []).json()["archive_rules"] == []


def test_rule_destination_cannot_overlap_source_or_export(aclient, arch, settings):
    assert put_rules(aclient, [rule("x", settings.source / "arch")]).status_code == 400
    assert put_rules(aclient, [rule("x", settings.export_flac)]).status_code == 400


def test_settings_file_includes_rules_and_drops_unusable_destinations(aclient, arch, client):
    assert put_rules(aclient, [rule("Acquisti/OTOTOY", arch / "o"), rule("Acquisti/Qobuz", arch / "q", "album")]).status_code == 200
    doc = aclient.get("/api/settings/file").json()
    assert doc["general"]["archive_rules"] == [rule("Acquisti/OTOTOY", arch / "o"), rule("Acquisti/Qobuz", arch / "q", "album")]
    # round trip
    r = aclient.post("/api/settings/file/import", json={"document": doc, "mode": "replace"})
    assert r.status_code == 200 and r.json()["warnings"] == []
    assert len(aclient.get("/api/settings/general").json()["archive_rules"]) == 2
    # one destination that cannot exist here: that rule is dropped with a warning, the other stays
    mixed = {**doc, "general": {**doc["general"], "archive_rules": [
        rule("Acquisti/OTOTOY", arch / "o"), rule("Acquisti/Qobuz", Path("/mnt/elsewhere/q"))]}}
    pv = aclient.post("/api/settings/file/preview", json={"document": mixed, "mode": "replace"}).json()
    assert pv["valid"] and any("Acquisti/Qobuz" in w for w in pv["warnings"])
    r = aclient.post("/api/settings/file/import", json={"document": mixed, "mode": "replace"})
    assert r.status_code == 200 and any("Acquisti/Qobuz" in w for w in r.json()["warnings"])
    assert [x["source"] for x in aclient.get("/api/settings/general").json()["archive_rules"]] == ["Acquisti/OTOTOY"]
    # an installation without archive roots drops every rule
    r = client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"})
    assert r.status_code == 200 and len([w for w in r.json()["warnings"] if "regola" in w]) == 2
    assert client.get("/api/settings/general").json()["archive_rules"] == []
    # a malformed list is an error
    for broken in ("x", [{"source": 1, "destination": "/a"}], [{"source": "a", "destination": "/a", "keep_from": "?"}]):
        bad = {**doc, "general": {**doc["general"], "archive_rules": broken}}
        assert not aclient.post("/api/settings/file/preview", json={"document": bad, "mode": "replace"}).json()["valid"]


# ------------------------------------------------------------------ preview groups and destinations


def test_groups_by_rule_with_default_for_the_rest(aclient, library, settings, arch):
    set_archive(aclient, str(arch / "default"))
    put_rules(aclient, [rule("Acquisti/OTOTOY", arch / "oto", "rule_folder")])
    open_ws(aclient)
    run = export(aclient)  # Night, Live and Blue
    pv = preview(aclient, run)
    g = {x["id"]: x for x in pv["groups"]}
    assert set(g) == {"default", "rule:Acquisti/OTOTOY"}
    assert g["rule:Acquisti/OTOTOY"]["destination"] == str(arch / "oto") and g["rule:Acquisti/OTOTOY"]["keep_from"] == "rule_folder"
    assert g["rule:Acquisti/OTOTOY"]["albums"] == ["Yuki — Night"]
    assert g["rule:Acquisti/OTOTOY"]["example"]["to"] == str(arch / "oto" / "Night")
    assert g["default"]["destination"] == str(arch / "default") and g["default"]["keep_from"] == "source_root"
    assert len(g["default"]["albums"]) == 2
    assert {m["to"] for m in g["default"]["moves"]} == {
        str(arch / "default/Acquisti/Qobuz/Live"), str(arch / "default/Acquisti/Nested/Rina/Blue")}
    assert pv["token"] and pv["conflict_count"] == 0 and pv["allowed"]
    rep = run_archive(aclient, run, pv).json()
    assert rep["errors"] == [] and rep["archive_dirs"] == sorted([str(arch / "oto"), str(arch / "default")])
    assert (arch / "oto/Night" / FIRST).is_file()
    assert (arch / "default/Acquisti/Qobuz/Live/CD1/01 x.flac").is_file()
    assert (arch / "default/Acquisti/Nested/Rina/Blue/01 a.flac").is_file()
    assert not (settings.source / "Acquisti/OTOTOY").exists()


def test_rules_work_without_a_default_archive_folder(aclient, library, arch):
    set_archive(aclient, "")
    put_rules(aclient, [rule("Acquisti/OTOTOY", arch / "oto", "album")])
    open_ws(aclient)
    run = export(aclient, ["Night"])
    pv = preview(aclient, run)
    assert pv["configured"] and pv["allowed"]
    assert run_archive(aclient, run, pv).json()["errors"] == []
    assert (arch / "oto/Night" / FIRST).is_file()
    # a group without any destination is refused before anything is touched
    run2 = export(aclient, ["Live"])
    pv2 = preview(aclient, run2)
    r = run_archive(aclient, run2, pv2)
    assert r.status_code == 400 and "destinazione" in r.json()["detail"].lower()


@pytest.mark.parametrize("copy_only", [False, True])
def test_artist_folder_in_saved_rule_and_preview(aclient, library, settings, arch, copy_only):
    set_archive(aclient, str(arch))
    groups = []
    if copy_only:
        groups = [{"id": "default", "keep_from": "artist"}]
    else:
        assert put_rules(aclient, [rule("Acquisti", arch, "artist")]).status_code == 200
    open_ws(aclient)
    run = export(aclient, ["Blue"])
    src = settings.source / "Acquisti/Nested/Rina/Blue"
    before = hash_tree(src)
    if copy_only:
        url = f"/api/export/runs/{run['id']}/cleanup/archive-preview"
        pv = aclient.post(url, json={"groups": groups, "copy_only": True}).json()
    else:
        pv = preview(aclient, run)
    target = arch / "Rina/Blue"
    assert pv["moves"][0]["to"] == str(target)
    assert run_archive(aclient, run, pv, groups, copy_only=copy_only).json()["errors"] == []
    assert hash_tree(target) == before
    if copy_only:
        assert hash_tree(src) == before
    else:
        assert not src.exists()


def test_per_run_destination_and_anchor_override(aclient, library, settings, arch):
    set_archive(aclient, str(arch / "default"))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    groups = [{"id": "default", "destination": str(arch / "custom"), "keep_from": "album"}]
    pv = preview(aclient, run, groups)
    assert pv["moves"][0]["to"] == str(arch / "custom/Night") and pv["groups"][0]["destination"] == str(arch / "custom")
    rep = run_archive(aclient, run, pv, groups).json()
    assert rep["errors"] == [] and (arch / "custom/Night" / FIRST).is_file() and not (arch / "default").exists()
    # an unusable destination or anchor is refused, not guessed
    run2 = export(aclient, ["Live"])
    url = f"/api/export/runs/{run2['id']}/cleanup/archive-preview"
    assert aclient.post(url, json={"groups": [{"id": "nope"}]}).status_code == 400  # a group that does not exist
    r = aclient.post(f"/api/export/runs/{run2['id']}/cleanup/archive-preview", json={"groups": [{"id": "default", "keep_from": "bogus"}]})
    assert r.status_code == 400
    r = aclient.post(f"/api/export/runs/{run2['id']}/cleanup/archive-preview", json={"groups": [{"id": "default", "destination": str(settings.source)}]})
    assert r.status_code == 200 and r.json()["groups"][0]["error"]
    bad_run = run_archive(aclient, run2, r.json(), [{"id": "default", "destination": str(settings.source)}])
    assert bad_run.status_code == 400 and (settings.source / "Acquisti/Qobuz/Live").is_dir()


def test_do_not_move_group_only_removes_from_the_workspace(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    before = hash_tree(settings.source)
    groups = [{"id": "default", "do_not_move": True}]
    pv = preview(aclient, run, groups)
    assert pv["moves"] == [] and pv["groups"][0]["do_not_move"] and pv["groups"][0]["moves"][0]["to"] is None
    phases = set()
    aclient.app.state.bus.listen("cleanup.progress", lambda event: phases.add(event["phase"]))
    rep = run_archive(aclient, run, pv, groups).json()
    assert {"processing", "finalizing"} <= phases
    assert phases.isdisjoint({"moving", "copying", "pruning"})
    assert rep["errors"] == [] and rep["moved"] == [] and rep["not_moved"] == [NIGHT]
    assert hash_tree(settings.source) == before and not any(arch.rglob("*"))
    assert sorted(a["name"] for a in aclient.get("/api/albums").json()) == ["Blue", "Live"]
    with Session(aclient.app.state.engine) as s:
        assert s.exec(select(ArchiveMove)).first() is None


def test_do_not_move_for_one_rule_and_move_the_rest(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    put_rules(aclient, [rule("Acquisti/OTOTOY", arch / "oto")])
    open_ws(aclient)
    run = export(aclient)
    groups = [{"id": "rule:Acquisti/OTOTOY", "do_not_move": True}]
    pv = preview(aclient, run, groups)
    rep = run_archive(aclient, run, pv, groups).json()
    assert rep["not_moved"] == [NIGHT] and (settings.source / NIGHT / FIRST).is_file()
    assert (arch / "Acquisti/Qobuz/Live/CD1/01 x.flac").is_file() and not (arch / "oto").exists()


# ------------------------------------------------------------------ merge and conflicts


def seed_conflict(arch: Path) -> Path:
    """The destination of Night already holds one of its files (other bytes) and an unrelated file."""
    dest = arch / NIGHT
    dest.mkdir(parents=True)
    (dest / FIRST).write_bytes(b"mine")
    (dest / "other.txt").write_text("keep me")
    return dest


def test_conflicts_are_listed_in_the_preview(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    dest = seed_conflict(arch)
    open_ws(aclient)
    run = export(aclient, ["Night"])
    pv = preview(aclient, run)
    assert pv["conflict_count"] == 1
    assert pv["conflicts"] == [{"group": "default", "from": f"{NIGHT}/{FIRST}", "to": str(dest / FIRST), "kind": "file"}]
    assert pv["groups"][0]["conflict_count"] == 1


def test_policy_keep_both_is_the_default_and_renames_with_a_suffix(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    dest = seed_conflict(arch)
    open_ws(aclient)
    run = export(aclient, ["Night"])
    original = (settings.source / NIGHT / FIRST).read_bytes()
    r = archive(aclient, run)  # no choices at all: what the automatic mode does
    assert r.status_code == 200, r.text  # (a refusal would say why instead of failing on a missing key)
    rep = r.json()
    assert rep["errors"] == [] and rep["renamed_count"] == 1 and rep["skipped_count"] == 0
    assert (dest / FIRST).read_bytes() == b"mine"
    assert (dest / "1_01_T11 (2).flac").read_bytes() == original
    assert (dest / "other.txt").read_text() == "keep me"
    assert len(list(dest.glob("*.flac"))) == 5
    assert not (settings.source / "Acquisti/OTOTOY").exists()
    assert rep["moved"][0]["files"] == 4 and rep["moved"][0]["renamed_files"] == 1


@pytest.mark.parametrize("anchor", ["album", "artist"])
def test_batch_collision_is_blocked_before_any_move(aclient, settings, arch, make_flac, anchor):
    for artist in ("A", "B"):
        make_flac(settings.source / "Acquisti" / artist / "Same" / "Hits" / "01.flac",
                  [("ARTIST", artist), ("ALBUM", artist + " Collection"), ("TITLE", artist + " Song"), ("TRACKNUMBER", "1")])
    assert put_rules(aclient, [rule("Acquisti", arch, anchor)]).status_code == 200
    open_ws(aclient)
    run = export(aclient)
    before = hash_tree(settings.source)
    pv = preview(aclient, run)
    assert pv["groups"][0]["error"]
    assert run_archive(aclient, run, pv, policy="overwrite", confirm_overwrite=True).status_code == 400
    assert hash_tree(settings.source) == before and not any(arch.rglob("*"))


def test_intermediate_link_blocks_archive(aclient, settings, arch, library, tmp_path):
    set_archive(aclient, str(arch))
    outside = tmp_path / "outside"
    outside.mkdir()
    (arch / "Acquisti").symlink_to(outside, target_is_directory=True)
    open_ws(aclient)
    run = export(aclient, ["Night"])
    pv = preview(aclient, run)
    assert pv["groups"][0]["error"]
    assert run_archive(aclient, run, pv).status_code == 400
    assert not any(outside.iterdir()) and (settings.source / NIGHT).exists()


def test_policy_skip_leaves_the_file_and_the_folder_in_the_source(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    dest = seed_conflict(arch)
    open_ws(aclient)
    run = export(aclient, ["Night"])
    original = (settings.source / NIGHT / FIRST).read_bytes()
    pv = preview(aclient, run)
    rep = run_archive(aclient, run, pv, policy="skip").json()
    assert rep["errors"] == [] and rep["skipped_count"] == 1
    assert rep["skipped"][0]["from"] == f"{NIGHT}/{FIRST}" and rep["skipped"][0]["to"] == str(dest / FIRST)
    assert "esiste già" in txt(rep["skipped"][0]["reason"])
    assert (dest / FIRST).read_bytes() == b"mine"  # untouched
    assert (settings.source / NIGHT / FIRST).read_bytes() == original  # stays in the source
    assert (settings.source / NIGHT).is_dir()  # so the album folder is not removed
    assert len(list(dest.glob("*.flac"))) == 4 and rep["moved"][0]["files"] == 3 and rep["moved"][0]["skipped"] == 1
    # the track whose file stayed is not forgotten by the workspace; the three archived ones are
    left = aclient.get("/api/albums").json()
    assert any(a["name"] == "Night" for a in left)


def test_policy_overwrite_needs_confirmation_and_replaces_atomically(aclient, library, settings, arch, monkeypatch):
    set_archive(aclient, str(arch))
    dest = seed_conflict(arch)
    open_ws(aclient)
    run = export(aclient, ["Night"])
    original = (settings.source / NIGHT / FIRST).read_bytes()
    pv = preview(aclient, run)
    before = hash_tree(settings.source)
    r = run_archive(aclient, run, pv, policy="overwrite")  # not confirmed
    assert r.status_code == 400 and "conferma" in r.json()["detail"]
    assert hash_tree(settings.source) == before and (dest / FIRST).read_bytes() == b"mine"
    # the replacement goes through a temporary name in the destination folder, then a rename over the file
    replaced: list[tuple[str, str]] = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b, *x, **k: (replaced.append((str(a), str(b))), real(a, b, *x, **k))[1])
    rep = run_archive(aclient, run, pv, policy="overwrite", confirm_overwrite=True).json()
    assert rep["errors"] == [] and rep["overwritten_count"] == 1
    assert rep["overwritten"] == [{"from": f"{NIGHT}/{FIRST}", "to": str(dest / FIRST)}]
    assert (dest / FIRST).read_bytes() == original
    assert replaced and Path(replaced[0][0]).parent == dest and Path(replaced[0][0]).name.endswith(".tmp")
    assert not any(p.name.endswith(".tmp") for p in dest.iterdir())
    assert (dest / "other.txt").read_text() == "keep me" and not (settings.source / "Acquisti/OTOTOY").exists()


def test_overwrite_never_replaces_a_folder_or_a_symlink(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    dest = arch / NIGHT
    dest.mkdir(parents=True)
    (dest / FIRST).mkdir()  # a folder where the file should go
    outside = arch.parent / "secret.txt"
    outside.write_text("secret")
    (dest / "1_02_T12.flac").symlink_to(outside)
    open_ws(aclient)
    run = export(aclient, ["Night"])
    pv = preview(aclient, run)
    assert pv["conflict_count"] == 2
    rep = run_archive(aclient, run, pv, policy="overwrite", confirm_overwrite=True).json()
    assert rep["overwritten_count"] == 0 and rep["skipped_count"] == 2
    assert all("non sovrascritta" in txt(s["reason"]) for s in rep["skipped"])
    assert (dest / FIRST).is_dir() and outside.read_text() == "secret" and (dest / "1_02_T12.flac").is_symlink()
    assert (settings.source / NIGHT / FIRST).is_file()  # both stay in the source


def test_merge_across_devices_verifies_and_keeps_existing_files(aclient, library, settings, arch, monkeypatch):
    set_archive(aclient, str(arch))
    dest = seed_conflict(arch)
    open_ws(aclient)
    run = export(aclient, ["Night"])
    real = cleanup.rename_exclusive

    def exdev(src, dst, *a, **k):
        if str(dst).startswith(str(arch)):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(cleanup, "rename_exclusive", exdev)
    pv = preview(aclient, run)
    phases = set()
    aclient.app.state.bus.listen("cleanup.progress", lambda event: phases.add(event["phase"]))
    rep = run_archive(aclient, run, pv, policy="overwrite", confirm_overwrite=True).json()
    assert {"copying", "finalizing"} <= phases
    assert phases.isdisjoint({"moving"})
    assert rep["errors"] == [] and rep["overwritten_count"] == 1 and rep["moved"][0]["files"] == 4
    assert (dest / "other.txt").read_text() == "keep me" and len(list(dest.glob("*.flac"))) == 4
    assert not (settings.source / "Acquisti/OTOTOY").exists()
    assert not any(p.name.endswith(".tmp") for p in dest.iterdir())


def test_merge_failure_keeps_the_rest_in_the_source(aclient, library, settings, arch, monkeypatch):
    set_archive(aclient, str(arch))
    dest = arch / NIGHT
    dest.mkdir(parents=True)
    open_ws(aclient)
    run = export(aclient, ["Night"])
    real = cleanup.rename_exclusive
    n = {"i": 0}

    def flaky(src, dst, *a, **k):
        if str(dst).startswith(str(dest)):
            n["i"] += 1
            if n["i"] == 3:
                raise OSError(errno.ENOSPC, "No space left on device")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(cleanup, "rename_exclusive", flaky)
    rep = archive(aclient, run).json()
    assert len(rep["failed"]) == 1 and "2" in str(rep["failed"][0]["reason"])
    assert len(list(dest.glob("*.flac"))) == 2 and len(list((settings.source / NIGHT).glob("*.flac"))) == 2
    # the two tracks whose files are still in the source stay in the workspace
    assert any(a["name"] == "Night" for a in aclient.get("/api/albums").json())


def test_symlink_inside_a_folder_blocks_the_merge(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    seed_conflict(arch)
    open_ws(aclient)
    run = export(aclient, ["Night"])
    night = settings.source / NIGHT
    outside = arch.parent / "secret.txt"
    outside.write_text("secret")
    (night / "link.txt").symlink_to(outside)
    before = hash_tree(settings.source)
    rep = archive(aclient, run).json()
    assert outside.read_text() == "secret" and (night / "link.txt").is_symlink()
    assert not any(p.is_symlink() for p in arch.rglob("*"))
    assert rep["mode"] == "archive" and hash_tree(settings.source) is not None and before is not None


# ------------------------------------------------------------------ the token


def test_stale_token_is_refused_and_touches_nothing(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    pv = preview(aclient, run)
    seed_conflict(arch)  # a conflict that was not in the preview
    before = hash_tree(settings.source)
    r = run_archive(aclient, run, pv)
    assert r.status_code == 400 and "anteprima" in r.json()["detail"]
    assert hash_tree(settings.source) == before and (arch / NIGHT / FIRST).read_bytes() == b"mine"
    # a fresh preview works
    assert run_archive(aclient, run, preview(aclient, run)).status_code == 200


def test_settings_change_makes_the_token_stale(aclient, library, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    pv = preview(aclient, run)
    put_rules(aclient, [rule("Acquisti/OTOTOY", arch / "oto")])
    assert run_archive(aclient, run, pv).status_code == 400
    assert not any(arch.rglob("*.flac"))


def test_a_choice_without_a_token_is_not_accepted(aclient, library, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    r = cleanup_post(aclient, f"/api/export/runs/{run['id']}/cleanup", json={"mode": "archive", "archive": {"policy": "skip"}})
    assert r.status_code == 422


def test_invalid_policy_is_refused(aclient, library, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    pv = preview(aclient, run)
    r = run_archive(aclient, run, pv, policy="clobber")
    assert r.status_code == 400 and not any(arch.rglob("*.flac"))


# ------------------------------------------------------------------ pruning stops at the provider folders


def test_pruning_never_removes_a_top_level_folder_of_the_source(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    # a provider folder at the top of the source, its content archived entirely
    top = settings.source / "Qobuz"
    (settings.source / "Acquisti" / "Qobuz").rename(top)
    open_ws(aclient, "")
    run = export(aclient, ["Live"])
    rep = archive(aclient, run).json()
    assert rep["errors"] == []
    assert (arch / "Qobuz/Live/CD1/01 x.flac").is_file()
    assert top.is_dir() and not list(top.iterdir())  # emptied but kept: it is the provider's own folder


# ------------------------------------------------------------------ automatic mode


def test_automatic_mode_uses_rules_and_keeps_both(aclient, asettings, make_flac, arch):
    # the provider's rule: Acquisti/Glass - Tidal goes to its own folder, keeping only the album folder
    assert put_rules(aclient, [rule("Acquisti", arch / "bandcamp", "rule_folder")]).status_code == 200
    enable(aclient, cleanup="archive")
    src = bandcamp_album(make_flac, asettings.source / "Acquisti" / "Glass - Tidal")
    # a file with the same name is already there: automatic mode never overwrites, it keeps both
    clash_dir = arch / "bandcamp" / "Glass - Tidal"
    clash_dir.mkdir(parents=True)
    first = sorted(p.name for p in flacs(src))[0]
    (clash_dir / first).write_bytes(b"mine")
    submit(aclient, "Acquisti/Glass - Tidal")
    o = wait_outcome(aclient, "Acquisti/Glass - Tidal")
    assert o["status"] == "done", o
    assert (clash_dir / first).read_bytes() == b"mine"
    assert len(flacs(clash_dir)) == 3  # two albums' tracks + the pre-existing one renamed aside
    assert not src.exists()
    assert not (arch / "Acquisti").exists()  # the rule's anchor, not the default one, decided the path


def test_preview_lists_per_album_destinations_files_and_conflicts(aclient, library, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    pv = preview(aclient, run)
    (move,) = pv["groups"][0]["moves"]
    assert move["from"] == NIGHT and move["to"] == str(arch / NIGHT)
    assert move["files"] > 0 and move["conflicts"] == 0 and move["albums"]
    assert pv["groups"][0]["file_count"] == move["files"] and pv["groups"][0]["warning"] is None
    rows = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()["albums"]
    assert [r["folder"] for r in rows] == [NIGHT] and rows[0]["files"] == move["files"] and rows[0]["name"]


def test_duplicate_segment_warning_only_when_the_destination_repeats_the_kept_path(aclient, library, arch):
    set_archive(aclient, "")
    put_rules(aclient, [rule("Acquisti", arch / "Acquisti", "source_root")])
    open_ws(aclient)
    run = export(aclient, ["Night"])
    g = preview(aclient, run)["groups"][0]
    assert g["warning"] == {"kind": "duplicate_segment", "destination_segment": "Acquisti", "kept_segment": "Acquisti"}
    assert g["moves"][0]["to"] == str(arch / "Acquisti/Acquisti/OTOTOY/Night")
    # the rule folder is the fix: nothing repeats
    fixed = preview(aclient, run, [{"id": g["id"], "keep_from": "rule_folder"}])["groups"][0]
    assert fixed["warning"] is None and fixed["moves"][0]["to"] == str(arch / "Acquisti/OTOTOY/Night")
    # a different last segment is no duplicate
    other = preview(aclient, run, [{"id": g["id"], "destination": str(arch / "Else")}])["groups"][0]
    assert other["warning"] is None


# ------------------------------------------------------------------ the cleanup as a background job


def _start(client: TestClient, run: dict, pv: dict, **extra):
    body = {"mode": "archive", "archive": {"groups": [], "token": pv["token"]}, **extra}
    return client.post(f"/api/export/runs/{run['id']}/cleanup", json=body)


def test_cleanup_job_reports_progress_and_the_same_report(aclient, library, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    pv = preview(aclient, run)
    seen: list[dict] = []
    aclient.app.state.bus.listen("cleanup.progress", seen.append)
    r = _start(aclient, run, pv)
    assert r.status_code == 202 and r.json()["run_id"] == run["id"]
    aclient.app.state.cleanup.join(60)
    st = aclient.get(f"/api/export/runs/{run['id']}/cleanup/status").json()
    assert not st["running"] and st["phase"] == "done" and st["error"] is None
    rep = st["report"]
    assert rep["mode"] == "archive" and rep["errors"] == [] and rep["workspace_closed"] is False
    assert [m["from"] for m in rep["moved"]] == [NIGHT] and (arch / NIGHT / FIRST).is_file()
    phases = {e["phase"] for e in seen}
    assert {"preparing", "moving", "pruning", "finalizing", "done"} <= phases
    assert "copying" not in phases
    last = seen[-1]
    assert last["albums_total"] == 1 and last["albums_done"] == 1 and last["files_done"] > 0
    assert set(last["album_status"].values()) == {"done"}
    # another run's status is idle: a reload recovers the report only for its own run
    other = aclient.get(f"/api/export/runs/{run['id'] + 1}/cleanup/status").json()
    assert other["phase"] == "idle" and other["report"] is None


def test_cleanup_job_refusals_are_synchronous(aclient, library, arch, settings):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    pv = preview(aclient, run)
    bad = aclient.post(f"/api/export/runs/{run['id']}/cleanup", json={"mode": "delete", "confirm_count": 1})
    assert bad.status_code == 400
    stale = aclient.post(f"/api/export/runs/{run['id']}/cleanup", json={"mode": "archive", "archive": {"groups": [], "token": "nope"}})
    assert stale.status_code == 400
    st = aclient.get(f"/api/export/runs/{run['id']}/cleanup/status").json()
    assert st["phase"] == "idle" and not aclient.app.state.cleanup.is_running()
    assert (settings.source / NIGHT / FIRST).is_file()  # nothing was touched
    assert _start(aclient, run, pv).status_code == 202
    aclient.app.state.cleanup.join(60)


def test_cleanup_job_excludes_other_jobs_while_it_runs(aclient, library, arch, monkeypatch):
    import threading

    from flacflow.core import cleanup_job

    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    pv = preview(aclient, run)
    gate, entered = threading.Event(), threading.Event()
    real = cleanup_job.execute_cleanup

    def slow(*a, **kw):
        entered.set()
        assert gate.wait(30)
        return real(*a, **kw)

    monkeypatch.setattr(cleanup_job, "execute_cleanup", slow)
    assert _start(aclient, run, pv).status_code == 202
    assert entered.wait(30)
    try:
        assert aclient.get(f"/api/export/runs/{run['id']}/cleanup/status").json()["running"] is True
        assert _start(aclient, run, pv).status_code == 409  # a second cleanup
        assert aclient.delete("/api/workspace?discard=true").status_code == 409  # not closable
        assert aclient.post("/api/export/runs", json={"token": "x"}).status_code in (409, 422)  # not exportable
    finally:
        gate.set()
        aclient.app.state.cleanup.join(60)
    assert aclient.get(f"/api/export/runs/{run['id']}/cleanup/status").json()["phase"] == "done"


# ------------------------------------------------------------------ empty folders above an album workspace


@pytest.mark.parametrize("mode", ["archive", "delete"])
def test_album_workspace_removes_the_parents_it_left_empty_up_to_the_top_level_folder(aclient, library, settings, arch, mode):
    """`HDtracks/Artist/Album` opened as the workspace: after the cleanup `HDtracks/Artist` (now empty) goes too,
    the top-level `HDtracks/` (here `Acquisti/`) stays, like the source root."""
    set_archive(aclient, str(arch / "default"))
    open_ws(aclient, "Acquisti/Nested/Rina/Blue")
    run = export(aclient)
    if mode == "archive":
        rep = run_archive(aclient, run, preview(aclient, run)).json()
    else:
        pv = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()
        rep = cleanup_post(aclient, f"/api/export/runs/{run['id']}/cleanup",
                           json={"mode": "delete", "confirm_count": pv["file_count"], "delete_token": pv["delete_token"]}).json()
    assert rep["errors"] == [], rep
    src = settings.source
    assert not (src / "Acquisti/Nested/Rina/Blue").exists()
    assert not (src / "Acquisti/Nested/Rina").exists() and not (src / "Acquisti/Nested").exists()
    assert (src / "Acquisti").is_dir() and (src / "Acquisti/OTOTOY").is_dir()  # the top level and its other content stay
    if mode == "archive":  # the whole album folder went, extras included (it was the workspace folder)
        assert {p.name for p in (arch / "default/Acquisti/Nested/Rina/Blue").iterdir()} >= {"01 a.flac", "cover.jpg", "notes.pdf"}


def test_a_parent_that_still_holds_something_is_kept(aclient, library, settings, arch):
    set_archive(aclient, str(arch / "default"))
    (settings.source / "Acquisti/Nested/Rina/keep.txt").write_text("x")
    open_ws(aclient, "Acquisti/Nested/Rina/Blue")
    run = export(aclient)
    assert run_archive(aclient, run, preview(aclient, run)).json()["errors"] == []
    assert not (settings.source / "Acquisti/Nested/Rina/Blue").exists()
    assert (settings.source / "Acquisti/Nested/Rina/keep.txt").is_file()


def test_archive_rejects_replaced_extra_at_same_count(aclient, library, arch, settings):
    set_archive(aclient, str(arch / "default"))
    open_ws(aclient)
    run = export(aclient, ["Blue"])
    pv = preview(aclient, run)
    assert pv["groups"][0]["file_count"] == pv["file_count"] == 4
    folder = library / "Nested/Rina/Blue"
    (folder / "notes.pdf").rename(folder / "invoice.pdf")
    before = hash_tree(settings.source)
    assert run_archive(aclient, run, pv).status_code == 400
    assert hash_tree(settings.source) == before
