"""Phase 8b: configurable export roots and per-destination base paths (DESIGN 12.6)."""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from conftest import hash_tree
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_cleanup import album_id, open_ws
from test_export import plan, run_export, std_profile
from test_history import cover_profile, hist_rows, prev

from flacflow.core.export import destinations as dst
from flacflow.core.export import planner
from flacflow.core.export.runner import purge_temp_files
from flacflow.db.models import HistoryFile
from flacflow.db.session import alembic_config, make_engine, run_migrations
from flacflow.main import create_app
from flacflow.settings import Settings


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "export"  # the single allowed root of the `one_root` settings


@pytest.fixture
def one_root(tmp_path: Path, settings: Settings, root: Path) -> Settings:
    return Settings(source=settings.source, config=settings.config, export_roots=str(root))


@pytest.fixture
def client1(one_root: Settings):
    with TestClient(create_app(one_root)) as c:
        yield c


def put_bases(client: TestClient, flac: str | None, mp3: str | None, base: dict | None = None):
    p = base or std_profile(client)
    body = {
        "name": p["name"],
        "flac": {**p["flac"], **({"base_path": flac} if flac is not None else {})},
        "mp3": {**p["mp3"], **({"base_path": mp3} if mp3 is not None else {})},
    }
    return client.put(f"/api/export-profiles/{p['id']}", json=body)


# ------------------------------------------------------------------ roots


def test_roots_default_to_legacy_variables(settings: Settings):
    assert settings.allowed_roots == [settings.export_flac, settings.export_mp3]
    assert settings.default_base("flac") == settings.export_flac


def test_roots_parsing_and_dedupe(tmp_path: Path):
    s = Settings(export_roots=f" {tmp_path}/a ,{tmp_path}/b/, {tmp_path}/a,,")
    assert s.allowed_roots == [tmp_path / "a", tmp_path / "b"]
    # the legacy default is not covered by the roots: a folder of the first root is used instead
    assert s.default_base("mp3") == tmp_path / "a" / "mp3"
    s2 = Settings(export_roots=str(tmp_path / "r"), export_flac=tmp_path / "r" / "flac")
    assert s2.default_base("flac") == tmp_path / "r" / "flac"


def test_roots_from_environment(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("FLACFLOW_EXPORT_ROOTS", f"{tmp_path}/x,{tmp_path}/y")
    assert Settings().allowed_roots == [tmp_path / "x", tmp_path / "y"]
    monkeypatch.delenv("FLACFLOW_EXPORT_ROOTS")
    monkeypatch.setenv("FLACFLOW_EXPORT_FLAC", f"{tmp_path}/lf")
    monkeypatch.setenv("FLACFLOW_EXPORT_MP3", f"{tmp_path}/lm")
    assert Settings().allowed_roots == [tmp_path / "lf", tmp_path / "lm"]


def test_startup_creates_roots_and_config_lists_them(client1: TestClient, root: Path):
    assert root.is_dir()
    cfg = client1.get("/api/config").json()
    assert cfg["export_roots"] == [
        {"path": str(root), "exists": True, "writable": True, "error": None}
    ]
    es = client1.get("/api/settings/export").json()
    assert es["roots"][0]["path"] == str(root) and es["default_bases"]["flac"] == str(root / "flac")


def test_root_overlapping_source_or_config_is_flagged(tmp_path: Path, settings: Settings):
    s = Settings(source=settings.source, config=tmp_path / "cfg",
                 export_roots=f"{settings.source / 'out'},{tmp_path / 'cfg'},{tmp_path}")
    statuses = dst.check_roots(s)
    assert all(st.error and "si sovrappone" in st.error for st in statuses)


# ------------------------------------------------------------------ base path validation


def test_seeded_profile_uses_the_default_bases(client1: TestClient, root: Path):
    p = std_profile(client1)
    assert p["flac"]["base_path"] == str(root / "flac") and p["mp3"]["base_path"] == str(root / "mp3")


def test_base_path_must_be_inside_a_root(client1: TestClient, root: Path, tmp_path: Path):
    r = put_bases(client1, str(tmp_path / "elsewhere"), None)
    assert r.status_code == 400 and "fuori dalle radici" in r.json()["detail"]
    assert put_bases(client1, "relative/dir", None).status_code == 400
    assert put_bases(client1, f"{root}/a/../../x", None).status_code == 400
    ok = put_bases(client1, str(root / "Musica"), str(root / "Musica"))
    assert ok.status_code == 200 and ok.json()["flac"]["base_path"] == str(root / "Musica")


def test_base_path_symlink_escaping_the_root_is_refused(client1: TestClient, root: Path, tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "link").symlink_to(outside)
    r = put_bases(client1, str(root / "link" / "sub"), None)
    assert r.status_code == 400 and "fuori dalle radici" in r.json()["detail"]


def test_base_path_overlap_with_source_config_workspace(tmp_path: Path, settings: Settings):
    s = Settings(source=settings.source, config=tmp_path / "root" / "cfg",
                 export_roots=f"{tmp_path / 'root'},{settings.source}")
    (settings.source / "Acquisti").mkdir(exist_ok=True)
    with TestClient(create_app(s)) as c:
        for bad, label in (
            (settings.source, "cartella sorgente"),
            (settings.source / "Acquisti" / "x", "cartella sorgente"),
            (tmp_path / "root" / "cfg", "configurazione"),
            (tmp_path / "root" / "cfg" / "d", "configurazione"),
        ):
            r = put_bases(c, str(bad), None)
            assert r.status_code == 400 and label in r.json()["detail"], (bad, r.text)
        # a base containing the config folder
        r = put_bases(c, str(tmp_path / "root"), None)
        assert r.status_code == 400 and "contiene" in r.json()["detail"]


def test_workspace_folder_is_checked_at_plan_time(tmp_path: Path, settings: Settings, library):
    s = Settings(source=settings.source, config=settings.config,
                 export_roots=f"{tmp_path / 'export'},{settings.source}")
    with TestClient(create_app(s)) as c:
        open_ws(c)
        p = std_profile(c)
        bad = settings.source / "Acquisti" / "out"
        # stored directly (as an older version / a hand-edited db could): the planner still refuses
        with Session(c.app.state.engine) as ses:
            from flacflow.db.models import ExportProfile

            row = ses.get(ExportProfile, p["id"])
            row.flac = {**row.flac, "base_path": str(bad)}
            ses.add(row)
            ses.commit()
        pl = plan(c, ("flac",))
        assert not pl["ok"] and any("workspace" in e or "sorgente" in e for e in pl["errors"])


@pytest.fixture
def alias(monkeypatch, tmp_path: Path, settings: Settings):
    """Pretend that ``alias_dir`` is the source folder mounted a second time: identical
    ``(st_dev, st_ino)`` although nothing in the paths says so."""
    real = dst.ident
    src_id = real(settings.source)

    def make(alias_dir: Path):
        target = alias_dir.resolve()

        def fake(p: Path):
            return src_id if p.resolve() == target else real(p)

        monkeypatch.setattr(dst, "ident", fake)
        return alias_dir

    return make


def test_alias_by_identity_is_detected_for_base_and_roots(
    alias, tmp_path: Path, settings: Settings, root: Path
):
    root.mkdir(exist_ok=True)
    mnt = alias(root / "Acquisti2")  # the source mounted under the export root
    mnt.mkdir()
    s = Settings(source=settings.source, config=settings.config, export_roots=str(root))
    guard = dst.Guard(s)
    # base path below / equal to the aliased source
    for p in (mnt, mnt / "a"):
        base, err = dst.validate_base(s, guard, str(p), "flac")
        assert base is None and "montata con un altro nome" in err, err
    # the root itself contains the aliased source (bounded search below it, same device)
    status = dst.check_roots(s)[0]
    assert status.error and "contiene" in status.error
    # a sibling is fine
    assert dst.validate_base(s, guard, str(root / "Musica"), "flac")[0] is not None


def test_alias_below_a_base_blocks_the_output_directory(
    alias, tmp_path: Path, settings: Settings, library, root: Path
):
    """The source is mounted deeper than the bounded search looks: the per-directory check of the
    planner still refuses to write into it."""
    deep = alias(root / "a" / "b" / "c" / "Acquisti2")
    deep.mkdir(parents=True)
    s = Settings(source=settings.source, config=settings.config, export_roots=str(root))
    with TestClient(create_app(s)) as c:
        open_ws(c)
        p = std_profile(c)
        base = root / "Musica"
        assert put_bases(c, str(base), str(base)).status_code == 200
        # template that walks into the aliased directory
        tpl = "a/b/c/Acquisti2/{title}"
        r = c.put(f"/api/export-profiles/{p['id']}", json={
            "name": p["name"], "flac": {**p["flac"], "base_path": str(root), "template": tpl},
            "mp3": {**p["mp3"], "base_path": str(root), "template": tpl},
        })
        # the base is the root: it contains the aliased source within... too deep for the search
        assert r.status_code == 200, r.text
        pl = plan(c, ("flac",))
        assert not pl["ok"]
        assert any("non si scrive mai nella sorgente" in e for i in pl["items"] for e in i["errors"])


def test_symlink_alias_is_caught_by_the_normalized_check(tmp_path: Path, settings: Settings, root: Path):
    root.mkdir(exist_ok=True)
    (root / "lnk").symlink_to(settings.source)
    s = Settings(source=settings.source, config=settings.config, export_roots=f"{root},{settings.source}")
    base, err = dst.validate_base(s, dst.Guard(s), str(root / "lnk" / "x"), "mp3")
    assert base is None and "si sovrappone" in err
    s = Settings(source=settings.source, config=settings.config, export_roots=str(root))
    base, err = dst.validate_base(s, dst.Guard(s), str(root / "lnk" / "x"), "mp3")
    assert base is None and "fuori dalle radici" in err


# ------------------------------------------------------------------ migration 0011


def test_migration_0011_profiles_and_history(tmp_path: Path):
    from alembic import command

    engine = make_engine(tmp_path / "m.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0010")
        conn.exec_driver_sql(
            "INSERT INTO exportprofile (id, name, position, flac, mp3) VALUES "
            "(1, 'Old', 0, '{\"template\": \"{title}\"}', '{\"template\": \"{title}\"}')"
        )
        conn.exec_driver_sql(
            "INSERT INTO historyrun (id, started_at, workspace_rel, profile_name, destinations) "
            "VALUES (1, '2026-01-01 00:00:00', '', 'Old', '[\"flac\"]')"
        )
        for i, (d, rel) in enumerate((("flac", "A/B/01.flac"), ("mp3", "A/B/01.mp3")), start=1):
            conn.exec_driver_sql(
                "INSERT INTO historyfile (id, run_id, kind, destination, dest_path, size, mtime_ns,"
                " sha256, src_rel, src_size, album_folder_rel, album_title, album_artist, status)"
                f" VALUES ({i}, 1, 'track', '{d}', '{rel}', 1, 1, 'x', 's', 1, '', '', '', 'verified')"
            )
    run_migrations(engine, {"flac": "/legacy/flac", "mp3": "/legacy/mp3/"})
    with engine.connect() as conn:
        flac, mp3 = conn.exec_driver_sql("SELECT flac, mp3 FROM exportprofile").one()
        rows = conn.exec_driver_sql(
            "SELECT destination, dest_path, base_path FROM historyfile ORDER BY id"
        ).fetchall()
    assert '"base_path": "/legacy/flac"' in flac and '"base_path": "/legacy/mp3"' in mp3
    assert rows == [
        ("flac", "/legacy/flac/A/B/01.flac", "/legacy/flac"),
        ("mp3", "/legacy/mp3/A/B/01.mp3", "/legacy/mp3"),
    ]
    engine.dispose()


# ------------------------------------------------------------------ settings import / export


def test_import_with_base_path_outside_current_roots_falls_back_with_warning(
    client1: TestClient, root: Path
):
    doc = client1.get("/api/settings/file").json()
    assert doc["export_profiles"][0]["flac"]["base_path"] == str(root / "flac")
    doc["export_profiles"][0]["flac"]["base_path"] = "/mnt/user/Music/FLAC"
    doc["export_profiles"][0]["mp3"]["base_path"] = str(root / "Mine")
    r = client1.post("/api/settings/file/import", json={"document": doc, "mode": "replace"})
    assert r.status_code == 200, r.text
    assert any("FLAC" in w and "/mnt/user/Music/FLAC" in w for w in r.json()["warnings"])
    p = std_profile(client1)
    assert p["flac"]["base_path"] == str(root / "flac")  # fallback: the default of this machine
    assert p["mp3"]["base_path"] == str(root / "Mine")  # a valid one is kept
    # an older document without base paths gets the defaults, silently
    for x in doc["export_profiles"]:
        x["flac"].pop("base_path")
        x["mp3"].pop("base_path")
    r = client1.post("/api/settings/file/import", json={"document": doc, "mode": "replace"})
    assert r.status_code == 200 and not any("cartella base" in w for w in r.json()["warnings"])


# ------------------------------------------------------------------ shared destinations


def test_same_base_for_both_destinations_exports_and_verifies(
    client1: TestClient, library: Path, root: Path, settings: Settings
):
    open_ws(client1)
    base = root / "Musica"
    p = cover_profile(client1)
    assert put_bases(client1, str(base), str(base), p).status_code == 200
    before = hash_tree(settings.source)
    pl = plan(client1, profile=client1.get("/api/export-profiles").json()[-1])
    assert pl["ok"], pl["errors"]
    assert pl["bases"] == {"flac": str(base), "mp3": str(base)}
    covers = pl["covers"]
    assert covers and sum(1 for c in covers if c["shared"]) == len(covers) // 2
    assert all(c["destination"] == "mp3" for c in covers if c["shared"])
    assert pl["existing_count"] == 0
    run = run_export(client1, pl)
    assert run["status"] == "done" and run["totals"]["error"] == 0 and run["totals"]["verify_failed"] == 0
    assert run["totals"]["verified"] >= pl["item_count"]
    assert (base / "Yuki/Night/Disc 1/01. T11.flac").is_file()
    assert (base / "Yuki/Night/Disc 1/01. T11.mp3").is_file()
    # cover.jpg once per album folder, recorded once in the history
    n_covers = sum(1 for r in hist_rows(client1) if r.kind == "cover")
    assert 0 < n_covers <= sum(1 for c in covers if not c["shared"])
    assert len(list(base.rglob("cover.jpg"))) == n_covers
    items = client1.get(f"/api/export/runs/{run['id']}/items?limit=500").json()["items"]
    shared = [i for i in items if i["kind"] == "cover" and i["status"] == "skipped"]
    assert sum(1 for i in shared if "Condiviso" in i["message"]) == sum(1 for c in covers if c["shared"])
    assert hash_tree(settings.source) == before
    # history stores absolute paths + the base
    rows = hist_rows(client1)
    assert all(r.dest_path.startswith(str(base) + "/") and r.base_path == str(base) for r in rows)
    # nothing is "previous" for the sibling destination's files
    again = plan(client1, profile=client1.get("/api/export-profiles").json()[-1])
    assert again["existing_count"] >= again["item_count"]
    assert all(not v for v in again["previous_exports"].values())


def test_identical_output_path_across_destinations_is_blocking(
    client1: TestClient, library: Path, root: Path, monkeypatch
):
    open_ws(client1)
    base = root / "Musica"
    assert put_bases(client1, str(base), str(base)).status_code == 200
    ok = plan(client1)
    assert ok["ok"]
    monkeypatch.setitem(planner.EXT, "mp3", "flac")  # both destinations now end in ".flac"
    pl = plan(client1)
    assert not pl["ok"]
    errs = [e for i in pl["items"] for e in i["errors"]]
    assert errs and any("Stesso file di destinazione" in e and "(MP3)" in e for e in errs)
    # the same base but different bases: no conflict
    assert put_bases(client1, str(base), str(root / "Other")).status_code == 200
    assert plan(client1)["ok"]


def test_case_variant_folders_are_not_split_between_destinations(
    client1: TestClient, library: Path, root: Path
):
    open_ws(client1)
    p = std_profile(client1)
    base = root / "Musica"
    r = client1.put(f"/api/export-profiles/{p['id']}", json={
        "name": p["name"],
        "flac": {**p["flac"], "base_path": str(base), "template": "{albumartist|artist}/{album}/{track:02}. {title}"},
        "mp3": {**p["mp3"], "base_path": str(base), "template": "{albumartist|artist}/{album}/{track:02}. {title}"},
    })
    assert r.status_code == 200
    pl = plan(client1, album_ids=[album_id(client1, "Blue")])
    dirs = {os.path.dirname(i["path"]) for i in pl["items"]}
    assert len(dirs) == 1


# ------------------------------------------------------------------ previous exports / history


def test_changed_base_lists_old_exports_and_deletion_stays_inside_the_old_base(
    client1: TestClient, library: Path, root: Path
):
    open_ws(client1)
    base = root / "Musica"
    assert put_bases(client1, str(base), str(base)).status_code == 200
    blue = [album_id(client1, "Blue")]
    run_export(client1, plan(client1, album_ids=blue))
    old = {(r.destination, r.kind): r for r in hist_rows(client1)}
    mp3_old = Path(old[("mp3", "track")].dest_path)
    flac_old = Path(old[("flac", "track")].dest_path)
    assert mp3_old.is_file() and flac_old.is_file()

    new_mp3 = root / "MP3"
    assert put_bases(client1, None, str(new_mp3)).status_code == 200
    pl = plan(client1, album_ids=blue)
    assert pl["ok"]
    mp3_prev = prev(pl, "mp3")
    assert mp3_prev and all(
        p["base_path"] == str(base) and p["old_path"].startswith(str(base)) and p["state"] == "unchanged"
        and p["new_path"].startswith(str(new_mp3)) for p in mp3_prev
    )
    assert prev(pl, "flac") == []  # the FLAC one did not move
    run = run_export(client1, pl, conflict="skip", delete_previous={"mp3": True})
    assert run["previous"]["counts"]["deleted"] == len(mp3_prev)
    assert not mp3_old.exists() and flac_old.is_file()
    assert base.is_dir()  # the old base itself is never pruned (it still holds the FLAC files)
    assert (new_mp3 / mp3_old.relative_to(base)).is_file()
    # empty folders were pruned below the old base only
    assert not (base / "Rina/Blue").exists() or any((base / "Rina/Blue").iterdir())


def test_pruning_never_goes_above_the_stored_base(client1: TestClient, library: Path, root: Path):
    open_ws(client1)
    base = root / "Musica" / "Deep" / "MP3"
    assert put_bases(client1, None, str(base)).status_code == 200
    blue = [album_id(client1, "Blue")]
    run_export(client1, plan(client1, ("mp3",), blue))
    assert put_bases(client1, None, str(root / "Elsewhere")).status_code == 200
    run_export(client1, plan(client1, ("mp3",), blue), delete_previous={"mp3": True})
    assert base.is_dir() and not any(base.iterdir())  # emptied, but the base and its parents stay
    assert (root / "Musica" / "Deep").is_dir()


def test_history_rows_outside_the_allowed_roots_are_never_touched(
    client1: TestClient, library: Path, root: Path, tmp_path: Path
):
    open_ws(client1)
    blue = [album_id(client1, "Blue")]
    run_export(client1, plan(client1, ("mp3",), blue))
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    with Session(client1.app.state.engine) as s:
        row = next(r for r in s.exec(select(HistoryFile)).all() if r.kind == "track")
        victim = foreign / "x.mp3"
        victim.write_bytes(b"data")
        row.base_path, row.dest_path = str(foreign), str(victim)
        row.size = 4
        s.add(row)
        s.commit()
    assert put_bases(client1, None, str(root / "New")).status_code == 200
    pl = plan(client1, ("mp3",), blue)
    entry = prev(pl, "mp3")
    assert entry and entry[0]["state"] == "outside"
    run_export(client1, pl, delete_previous={"mp3": True})
    assert victim.read_bytes() == b"data"


# ------------------------------------------------------------------ temp purge


def test_startup_purge_covers_every_root(tmp_path: Path, settings: Settings):
    a, b = tmp_path / "ra", tmp_path / "rb"
    stale = []
    for r in (a, b):
        d = r / "x" / "y"
        d.mkdir(parents=True)
        f = d / f".fftmp-{uuid.uuid4().hex}.flac"
        f.write_bytes(b"x")
        stale.append(f)
    keep = tmp_path / "other" / f".fftmp-{uuid.uuid4().hex}.flac"
    keep.parent.mkdir()
    keep.write_bytes(b"x")  # outside every root: not ours
    s = Settings(source=settings.source, config=settings.config, export_roots=f"{a},{b}")
    with TestClient(create_app(s)):
        assert not any(f.exists() for f in stale)
    assert keep.exists()


def test_purge_is_bounded_and_skips_forbidden_directories(tmp_path: Path, settings: Settings):
    deep = tmp_path / "r"
    for i in range(20):
        deep = deep / f"d{i}"
    deep.mkdir(parents=True)
    far = deep / f".fftmp-{uuid.uuid4().hex}"
    far.write_bytes(b"x")
    assert purge_temp_files([tmp_path / "r"]) == 0 and far.exists()  # beyond the depth cap
    guarded = tmp_path / "r2" / "src"
    guarded.mkdir(parents=True)
    t = guarded / f".fftmp-{uuid.uuid4().hex}"
    t.write_bytes(b"x")
    assert purge_temp_files([tmp_path / "r2"], None, lambda p: "no" if p == guarded.resolve() else None) == 0
    assert t.exists()
    assert purge_temp_files([tmp_path / "r2"]) == 1


# ------------------------------------------------------------------ folder picker API


def test_folder_picker_endpoints(client1: TestClient, root: Path, tmp_path: Path):
    top = client1.get("/api/export/folders").json()
    assert [e["path"] for e in top["entries"]] == [str(root)]
    r = client1.post("/api/export/folders", json={"parent": str(root), "name": "Musica"})
    assert r.status_code == 201 and (root / "Musica").is_dir()
    assert client1.post("/api/export/folders", json={"parent": str(root), "name": "Musica"}).status_code == 409
    for bad in ("..", "a/b", ""):
        assert client1.post("/api/export/folders", json={"parent": str(root), "name": bad}).status_code in (400, 422)
    assert client1.post("/api/export/folders", json={"parent": str(tmp_path), "name": "x"}).status_code == 400
    sub = client1.get("/api/export/folders", params={"path": str(root)}).json()
    assert sub["is_root"] and sub["parent"] is None
    assert [e["name"] for e in sub["entries"]] == ["Musica"]
    (root / "Musica" / "Sub").mkdir()
    sub = client1.get("/api/export/folders", params={"path": str(root / "Musica")}).json()
    assert sub["parent"] == str(root) and [e["name"] for e in sub["entries"]] == ["Sub"]
    assert client1.get("/api/export/folders", params={"path": str(tmp_path)}).status_code == 400
    assert client1.get("/api/export/folders", params={"path": str(root / "nope")}).status_code == 404
    assert client1.get("/api/export/folders", params={"path": "rel"}).status_code == 400
    # a symlink leaving the root is not listed
    (root / "esc").symlink_to(tmp_path)
    names = [e["name"] for e in client1.get("/api/export/folders", params={"path": str(root)}).json()["entries"]]
    assert "esc" not in names
