"""Apply structure (DESIGN 14.7)."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import pytest
from conftest import txt, wait_until
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from mutagen.id3 import COMM, ID3, TALB, TIT2, TPE1, TPE2, TPOS, TRCK, TXXX
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus

from flacflow.core import restructure as rs
from flacflow.core import template as tpl
from flacflow.core.export import lossy_encoder
from flacflow.main import create_app
from flacflow.settings import Settings

TPL = "{albumartist|artist}/{album}/{multidisc?CD{disc}/}{track:02} {title}"
needs_opus = pytest.mark.skipif(lossy_encoder.encoder_missing("opus") is not None, reason="ffmpeg senza libopus")
needs_aac = pytest.mark.skipif(lossy_encoder.encoder_missing("aac") is not None, reason="ffmpeg senza aac")

# ------------------------------------------------------------------ fixtures


@pytest.fixture(scope="session")
def base_lossy(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("lossy")
    out = {}
    for name, codec in (("mp3", "libmp3lame"), ("opus", "libopus"), ("m4a", "aac")):
        p = d / f"base.{name}"
        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.3:sample_rate=48000",
             "-ac", "2", "-c:a", codec, str(p)], check=False,
        )
        if p.exists():
            out[name] = p
    return out


@pytest.fixture
def root(settings: Settings) -> Path:
    settings.export_flac.mkdir(parents=True, exist_ok=True)
    return settings.export_flac


def tags(album="Blue", artist="Rina", title="One", track="1", **extra) -> list[tuple[str, str]]:
    return [("ALBUM", album), ("ARTIST", artist), ("TITLE", title), ("TRACKNUMBER", track), *extra.items()]


def plan_of(root: Path, template: str = TPL) -> rs.Plan:
    return rs.build_plan(root, template, tpl.SanitizeConfig(), re.compile(r"(?:cd|disc)\s*(?P<disc>\d+)", re.I))


def start_preview(client: TestClient, root: Path, template: str = TPL):
    return client.post("/api/restructure/preview", json={"path": str(root), "template": template})


def wait_idle(client: TestClient, timeout: float = 30) -> dict:
    def done():
        st = client.get("/api/restructure").json()
        return st if not st["running"] else None

    return wait_until(done, timeout, 0.02, "the restructure job to be idle")


def preview(client: TestClient, root: Path, template: str = TPL):
    """Start the scan job and fetch its plan (GET); a refused start comes back as it is."""
    r = start_preview(client, root, template)
    if r.status_code != 202:
        return r
    wait_idle(client)
    return client.get("/api/restructure/preview")


def wait_job(client: TestClient, timeout: float = 30) -> dict:
    time.sleep(0.05)  # let the job register as running

    def done():
        return not client.get("/api/restructure").json()["running"]

    wait_until(done, timeout, what="the restructure job")
    return client.get("/api/restructure/report").json()


def run(client: TestClient, root: Path, template: str = TPL, files: list[str] | None = None, token: str | None = None):
    pv = preview(client, root, template).json()
    ids = files if files is not None else [f["id"] for a in pv["albums"] for f in a["files"]]
    return client.post(
        "/api/restructure",
        json={"path": str(root), "template": template, "token": token or pv["token"], "files": ids},
    )


def rels(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


# ------------------------------------------------------------------ tag reading


def test_reads_flac_tags(root: Path, make_flac):
    f = make_flac(root / "a.flac", tags(Album_="x") if False else [("album", "Blue"), ("ARTIST", "Rina"), ("TRACKNUMBER", "3/9")])
    t = rs.read_audio_tags(f, "flac")
    assert t["ALBUM"] == ["Blue"] and t["TRACKNUMBER"] == ["3/9"]


def test_reads_mp3_tags_normalized(root: Path, base_lossy):
    import shutil

    p = root / "a.mp3"
    shutil.copyfile(base_lossy["mp3"], p)
    id3 = ID3()
    id3.add(TIT2(encoding=3, text=["Song"]))
    id3.add(TPE1(encoding=3, text=["Rina"]))
    id3.add(TPE2(encoding=3, text=["Rina & Co"]))
    id3.add(TALB(encoding=3, text=["Blue"]))
    id3.add(TRCK(encoding=3, text=["3/9"]))
    id3.add(TPOS(encoding=3, text=["2/2"]))
    id3.add(TXXX(encoding=3, desc="DISCTOTAL", text=["2"]))
    id3.add(COMM(encoding=3, lang="eng", desc="", text=["hi"]))
    id3.save(p)
    t = rs.read_audio_tags(p, "mp3")
    assert t["TITLE"] == ["Song"] and t["ALBUMARTIST"] == ["Rina & Co"] and t["ALBUM"] == ["Blue"]
    assert t["TRACKNUMBER"] == ["3/9"] and t["DISCNUMBER"] == ["2/2"] and t["DISCTOTAL"] == ["2"]
    assert t["COMMENT"] == ["hi"]


@needs_opus
def test_reads_opus_tags(root: Path, base_lossy):
    import shutil

    p = root / "a.opus"
    shutil.copyfile(base_lossy["opus"], p)
    f = OggOpus(p)
    f["title"], f["album"], f["albumartist"], f["tracknumber"] = ["Song"], ["Blue"], ["Rina"], ["4"]
    f.save()
    t = rs.read_audio_tags(p, "opus")
    assert t["TITLE"] == ["Song"] and t["ALBUMARTIST"] == ["Rina"] and t["TRACKNUMBER"] == ["4"]


@needs_aac
def test_reads_m4a_tags(root: Path, base_lossy):
    import shutil

    p = root / "a.m4a"
    shutil.copyfile(base_lossy["m4a"], p)
    f = MP4(p)
    f["\xa9nam"], f["\xa9alb"], f["aART"], f["trkn"], f["disk"] = ["Song"], ["Blue"], ["Rina"], [(5, 9)], [(1, 2)]
    f.save()
    t = rs.read_audio_tags(p, "aac")
    assert t["TITLE"] == ["Song"] and t["ALBUM"] == ["Blue"] and t["ALBUMARTIST"] == ["Rina"]
    assert t["TRACKNUMBER"] == ["5/9"] and t["DISCNUMBER"] == ["1/2"]


def test_mixed_formats_in_one_plan(root: Path, make_flac, base_lossy):
    import shutil

    make_flac(root / "in" / "a.flac", tags(title="A", track="1"))
    if "mp3" in base_lossy:
        shutil.copyfile(base_lossy["mp3"], root / "in" / "b.mp3")
        id3 = ID3()
        for fr in (TIT2(encoding=3, text=["B"]), TPE1(encoding=3, text=["Rina"]), TALB(encoding=3, text=["Blue"]),
                   TRCK(encoding=3, text=["2"])):
            id3.add(fr)
        id3.save(root / "in" / "b.mp3")
    plan = plan_of(root)
    assert plan.new_path["in/a.flac"] == "Rina/Blue/01 A.flac"
    assert plan.new_path["in/b.mp3"] == "Rina/Blue/02 B.mp3"  # the extension of each file is kept


# ------------------------------------------------------------------ multidisc


def test_multidisc_from_distinct_discs_in_the_set(root: Path, make_flac):
    for d in (1, 2):
        make_flac(root / "x" / f"{d}.flac", tags(title=f"T{d}", track="1", DISCNUMBER=str(d)))
    make_flac(root / "x" / "solo.flac", tags(album="Single", title="S", track="1", DISCNUMBER="1"))
    plan = plan_of(root)
    assert plan.new_path["x/1.flac"] == "Rina/Blue/CD1/01 T1.flac"
    assert plan.new_path["x/2.flac"] == "Rina/Blue/CD2/01 T2.flac"
    assert plan.new_path["x/solo.flac"] == "Rina/Single/01 S.flac"  # one disc: no CD folder


def test_multidisc_from_disctotal_and_folder_name(root: Path, make_flac):
    make_flac(root / "x" / "a.flac", tags(title="A", DISCNUMBER="1", DISCTOTAL="2"))
    make_flac(root / "y" / "CD2" / "b.flac", tags(album="Other", title="B"))
    make_flac(root / "y" / "CD1" / "c.flac", tags(album="Other", title="C"))
    plan = plan_of(root)
    assert plan.new_path["x/a.flac"] == "Rina/Blue/CD1/01 A.flac"
    # no DISCNUMBER tag: the disc folder name counts, like in the workspace
    assert plan.new_path["y/CD2/b.flac"] == "Rina/Other/CD2/01 B.flac"


# ------------------------------------------------------------------ preview exclusions


def test_dots_only_preview_and_collision(root: Path, make_flac, client: TestClient):
    make_flac(root / "loose" / "01.flac", tags(title="..."))
    assert client.put("/api/settings/export", json={"dots_only": "·"}).is_success
    body = preview(client, root).json()
    assert body["albums"][0]["files"][0]["to"] == "Rina/Blue/01 ···.flac"
    make_flac(root / "loose" / "other.flac", tags(title="···"))
    body = preview(client, root).json()
    assert body["totals"]["conflicts"] == 2
    assert body["totals"]["movable"] == 0


def test_preview_exclusions(root: Path, make_flac, client: TestClient):
    make_flac(root / "Rina" / "Blue" / "01 One.flac", tags())  # already in place
    make_flac(root / "loose" / "m.flac", [("ALBUM", "Blue"), ("ARTIST", "Rina"), ("TRACKNUMBER", "2")])  # no title
    make_flac(root / "loose" / "n.flac", [("TITLE", "N"), ("TRACKNUMBER", "1"), ("ARTIST", "Rina")])  # no album
    make_flac(root / "loose" / "ok.flac", tags(title="Two", track="2"))
    (root / "loose" / "junk.flac").write_bytes(b"not audio")
    body = preview(client, root).json()
    assert [f["to"] for a in body["albums"] for f in a["files"]] == ["Rina/Blue/02 Two.flac"]
    assert body["in_place"] == ["Rina/Blue/01 One.flac"]
    missing = {m["path"]: m["reasons"] for m in body["missing"]}
    assert set(missing) == {"loose/m.flac", "loose/n.flac"}
    assert any("{title}" in r for r in missing["loose/m.flac"])
    assert [u["path"] for u in body["unreadable"]] == ["loose/junk.flac"]
    t = body["totals"]
    assert (t["movable"], t["in_place"], t["missing"], t["unreadable"], t["conflicts"]) == (1, 1, 2, 1, 0)


def test_conflicts_existing_pair_and_case_only(root: Path, make_flac):
    make_flac(root / "a" / "1.flac", tags(title="Taken"))
    (root / "Rina" / "Blue").mkdir(parents=True)
    (root / "Rina" / "Blue" / "01 taken.FLAC").write_bytes(b"x")  # a file that stays: differs only by case
    make_flac(root / "b" / "1.flac", tags(title="Twin", track="2"))
    make_flac(root / "b" / "2.flac", tags(title="TWIN", track="2"))  # twin of the previous, case only
    make_flac(root / "c" / "1.flac", tags(title="Free", track="3"))
    plan = plan_of(root)
    assert "a/1.flac" in plan.conflicts and "esiste già" in txt(plan.conflicts["a/1.flac"][1])
    assert {"b/1.flac", "b/2.flac"} <= set(plan.conflicts)
    assert "altro file spostato" in txt(plan.conflicts["b/1.flac"][1])
    assert set(plan.new_path) == {"c/1.flac"}


def test_case_only_rename_is_not_a_conflict(root: Path, make_flac):
    make_flac(root / "Rina" / "Blue" / "01 one.flac", tags(title="One"))
    plan = plan_of(root)
    assert plan.new_path == {"Rina/Blue/01 one.flac": "Rina/Blue/01 One.flac"} and not plan.conflicts


def test_symlinks_are_skipped(root: Path, make_flac, tmp_path: Path):
    outside = make_flac(tmp_path / "elsewhere" / "x.flac", tags(title="Out"))
    (root / "l.flac").symlink_to(outside)
    (root / "ldir").symlink_to(outside.parent)
    make_flac(root / "z" / "ok.flac", tags())
    plan = plan_of(root)
    assert set(plan.audio) == {"z/ok.flac"} and sorted(plan.inv.symlinks) == ["l.flac", "ldir"]


# ------------------------------------------------------------------ run: moves, related, playlists


def make_album(root: Path, make_flac) -> None:
    for n in (1, 2):
        make_flac(root / "old" / f"{n}.flac", tags(title=f"T{n}", track=str(n)))
    (root / "old" / "cover.jpg").write_bytes(b"jpg")
    (root / "old" / "booklet.pdf").write_bytes(b"pdf")
    (root / "old" / "rip.log").write_bytes(b"log")
    (root / "old" / "odd.xyz").write_bytes(b"stays")
    (root / "old" / "Blue.m3u8").write_text("#EXTM3U\n#EXTINF:1,x\n1.flac\n#EXTINF:1,y\n2.flac\n../other/z.flac\n", encoding="utf-8")
    (root / "old" / "flacflow.json").write_text(
        json.dumps({"format": "flacflow-manifest", "files": [{"path": "1.flac", "size": 1}, {"path": "cover.jpg", "size": 1}]}),
        encoding="utf-8",
    )


def test_run_moves_related_files_and_rewrites_playlist(client: TestClient, root: Path, make_flac):
    make_album(root, make_flac)
    ino = (root / "old" / "1.flac").stat().st_ino
    assert run(client, root).status_code == 202
    rep = wait_job(client)
    new = root / "Rina" / "Blue"
    assert rels(root) == {
        "Rina/Blue/01 T1.flac", "Rina/Blue/02 T2.flac", "Rina/Blue/cover.jpg", "Rina/Blue/booklet.pdf",
        "Rina/Blue/rip.log", "Rina/Blue/Blue.m3u8", "Rina/Blue/flacflow.json", "old/odd.xyz",
    }
    assert (new / "01 T1.flac").stat().st_ino == ino  # same filesystem: a real rename
    pl = (new / "Blue.m3u8").read_text()
    assert pl.splitlines() == ["#EXTM3U", "#EXTINF:1,x", "01 T1.flac", "#EXTINF:1,y", "02 T2.flac", "../../other/z.flac"]
    man = json.loads((new / "flacflow.json").read_text())
    assert [f["path"] for f in man["files"]] == ["01 T1.flac", "cover.jpg"]
    t = rep["totals"]
    assert (t["moved"], t["renamed"], t["copied"], t["failed"]) == (2, 2, 0, 0)
    assert t["related_moved"] == 5 and t["playlists_rewritten"] == 1 and t["manifests_rewritten"] == 1
    assert (root / "old").is_dir()  # odd.xyz is still there: the folder is not empty
    assert not any(f["status"] == "failed" for f in rep["files"])


def test_related_follow_through_disc_folders(client: TestClient, root: Path, make_flac):
    for d in (1, 2):
        make_flac(root / "alb" / f"CD{d}" / "a.flac", tags(title=f"T{d}", track="1", DISCNUMBER=str(d)))
        (root / "alb" / f"CD{d}" / "disc.cue").write_text("cue")
    (root / "alb" / "cover.png").write_bytes(b"png")  # in the album folder, which has no audio of its own
    pv = preview(client, root).json()
    assert pv["totals"]["related"] == 3
    assert run(client, root).status_code == 202
    wait_job(client)
    assert rels(root) == {
        "Rina/Blue/CD1/01 T1.flac", "Rina/Blue/CD2/01 T2.flac", "Rina/Blue/CD1/disc.cue",
        "Rina/Blue/CD2/disc.cue", "Rina/Blue/cover.png",
    }
    assert not (root / "alb").exists()


def test_related_stay_when_folder_splits(client: TestClient, root: Path, make_flac):
    make_flac(root / "mix" / "1.flac", tags(title="A", track="1"))
    make_flac(root / "mix" / "2.flac", tags(album="Red", title="B", track="1"))
    (root / "mix" / "cover.jpg").write_bytes(b"jpg")  # two albums leave the folder: nobody takes the cover
    assert run(client, root).status_code == 202
    wait_job(client)
    assert "mix/cover.jpg" in rels(root)


def test_related_conflict_is_skipped_not_overwritten(client: TestClient, root: Path, make_flac):
    make_flac(root / "old" / "1.flac", tags())
    (root / "old" / "cover.jpg").write_bytes(b"new cover")
    (root / "Rina" / "Blue").mkdir(parents=True)
    (root / "Rina" / "Blue" / "Cover.JPG").write_bytes(b"mine")
    pv = preview(client, root).json()
    assert pv["totals"]["related_skipped"] == 1
    assert run(client, root).status_code == 202
    rep = wait_job(client)
    assert (root / "Rina" / "Blue" / "Cover.JPG").read_bytes() == b"mine"
    assert (root / "old" / "cover.jpg").read_bytes() == b"new cover"
    assert rep["totals"]["related_skipped"] == 1


def test_chain_of_moves_waits_for_the_freed_path(client: TestClient, root: Path, make_flac):
    t = "{track:02}"
    make_flac(root / "01.flac", tags(title="P", track="2"))  # -> 02.flac, taken until Q leaves
    make_flac(root / "02.flac", tags(title="Q", track="5"))  # -> 05.flac
    assert run(client, root, t).status_code == 202
    rep = wait_job(client)
    assert rep["totals"]["moved"] == 2 and rep["totals"]["failed"] == 0
    assert FLAC(root / "02.flac").tags["TITLE"] == ["P"] and FLAC(root / "05.flac").tags["TITLE"] == ["Q"]


def test_swap_is_refused_without_overwriting(client: TestClient, root: Path, make_flac):
    make_flac(root / "01.flac", tags(title="P", track="2"))
    make_flac(root / "02.flac", tags(title="Q", track="1"))
    assert run(client, root, "{track:02}").status_code == 202
    rep = wait_job(client)
    assert rep["totals"]["moved"] == 0 and rep["totals"]["failed"] == 2
    assert FLAC(root / "01.flac").tags["TITLE"] == ["P"] and FLAC(root / "02.flac").tags["TITLE"] == ["Q"]


def test_unselected_files_stay(client: TestClient, root: Path, make_flac):
    make_album(root, make_flac)
    assert run(client, root, files=["old/1.flac"]).status_code == 202
    wait_job(client)
    got = rels(root)
    assert "Rina/Blue/01 T1.flac" in got and "old/2.flac" in got
    assert "old/cover.jpg" in got  # an album that does not move completely keeps its related files


# ------------------------------------------------------------------ cross filesystem


def test_cross_filesystem_copy_verify_delete(client: TestClient, root: Path, make_flac, monkeypatch):
    make_album(root, make_flac)
    expected = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / "old").glob("*.flac")}
    real = os.rename

    def exdev(src, dst, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    real_link = os.link

    def link_exdev(src, dst, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
        if ".flacflow-" in str(src):  # publishing the verified copy works (same folder)
            return real_link(src, dst, *a, **kw)
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(os, "rename", exdev)
    monkeypatch.setattr(os, "link", link_exdev)
    assert run(client, root).status_code == 202
    rep = wait_job(client)
    monkeypatch.setattr(os, "rename", real)
    monkeypatch.setattr(os, "link", real_link)
    t = rep["totals"]
    assert (t["moved"], t["copied"], t["renamed"], t["failed"]) == (2, 2, 0, 0)
    assert rep["files"][0]["method"] == "copy"
    new = root / "Rina" / "Blue"
    assert hashlib.sha256((new / "01 T1.flac").read_bytes()).hexdigest() == expected[root / "old" / "1.flac"]
    assert not (root / "old" / "1.flac").exists()
    assert not any(p.name.startswith(".flacflow-") for p in root.rglob("*"))  # no temporary leftovers


def test_cross_filesystem_failed_verification_keeps_the_original(root: Path, make_flac, monkeypatch):
    import threading

    src = make_flac(root / "a.flac", tags())
    dstp = root / "b" / "a.flac"
    dstp.parent.mkdir()
    monkeypatch.setattr(rs, "_sha256", lambda *a, **k: "0" * 64)
    with pytest.raises(OSError, match="sha256"):
        rs.copy_verify_delete(src, dstp, threading.Event())
    assert src.exists() and not dstp.exists() and list(dstp.parent.iterdir()) == []


# ------------------------------------------------------------------ empty folders


def test_empty_folders_removed_up_to_the_chosen_folder(client: TestClient, root: Path, make_flac):
    make_flac(root / "a" / "b" / "c" / "1.flac", tags())
    make_flac(root / "keep" / "deep" / "x.flac", tags(album="Other", title="X"))
    (root / "keep" / "deep" / "note.xyz").write_text("stays")
    (root / "empty-before").mkdir()
    rep = None
    assert run(client, root).status_code == 202
    rep = wait_job(client)
    assert root.is_dir()  # the chosen folder is never removed
    assert not (root / "a").exists()
    assert (root / "keep" / "deep" / "note.xyz").exists()
    assert (root / "empty-before").is_dir()  # not emptied by us: untouched
    assert set(rep["removed_folders"]) == {"a", "a/b", "a/b/c"}


# ------------------------------------------------------------------ stale token, guard, cancel


def test_stale_token_is_409(client: TestClient, root: Path, make_flac):
    make_flac(root / "old" / "1.flac", tags())
    pv = preview(client, root).json()
    make_flac(root / "old" / "2.flac", tags(title="Late", track="2"))  # the tree changed
    r = client.post("/api/restructure", json={"path": str(root), "template": TPL, "token": pv["token"], "files": ["old/1.flac"]})
    assert r.status_code == 409 and "anteprima" in r.json()["detail"]
    assert (root / "old" / "1.flac").exists()
    # a different template is a different plan too
    r = client.post("/api/restructure", json={"path": str(root), "template": "{title}", "token": pv["token"], "files": ["old/1.flac"]})
    assert r.status_code == 409


def test_unknown_file_and_invalid_template(client: TestClient, root: Path, make_flac):
    make_flac(root / "old" / "1.flac", tags())
    pv = preview(client, root).json()
    r = client.post("/api/restructure", json={"path": str(root), "template": TPL, "token": pv["token"], "files": ["nope.flac"]})
    assert r.status_code == 400
    assert preview(client, root, "{album").status_code == 400
    assert client.post("/api/restructure/template-check", json={"template": "{album"}).json()["ok"] is False
    assert client.post("/api/restructure/template-check", json={"template": TPL}).json()["ok"] is True


def test_guard_refuses_outside_source_config(client: TestClient, settings: Settings, root: Path, tmp_path: Path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    for p in (outside, settings.source, settings.config, "relative/path", "/", str(root / "..")):
        r = preview(client, p)  # type: ignore[arg-type]
        assert r.status_code == 400, p
        r = client.post("/api/restructure", json={"path": str(p), "template": TPL, "token": "x", "files": ["a"]})
        assert r.status_code == 400, p


def test_guard_refuses_staging_folder(tmp_path: Path):
    src, cfg, exp = (tmp_path / n for n in ("source", "config", "export"))
    for d in (src, cfg, exp / "stg", exp / "ok"):
        d.mkdir(parents=True)
    s = Settings(source=src, config=cfg, export_roots=str(exp), staging=exp / "stg")
    with TestClient(create_app(s)) as c:
        assert preview(c, exp / "stg").status_code == 400
        assert preview(c, exp / "ok").status_code == 200


def test_reference_root_is_refused(tmp_path: Path):
    src, cfg, exp, ref = (tmp_path / n for n in ("source", "config", "export", "reference"))
    for d in (src, cfg, exp, ref / "lib"):
        d.mkdir(parents=True)
    s = Settings(source=src, config=cfg, export_roots=str(exp), reference_roots=str(ref))
    with TestClient(create_app(s)) as c:
        r = preview(c, ref / "lib")
        assert r.status_code == 400 and "sola lettura" in r.json()["detail"]
        r = c.post("/api/restructure", json={"path": str(ref), "template": TPL, "token": "x", "files": ["a"]})
        assert r.status_code == 400 and "sola lettura" in r.json()["detail"]
        assert preview(c, exp).status_code == 200


def test_guard_blocks_a_symlinked_target_folder(client: TestClient, root: Path, make_flac, tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "Rina").symlink_to(outside)  # "Rina" is a link to somewhere else
    make_flac(root / "old" / "1.flac", tags())
    assert run(client, root).status_code == 202
    rep = wait_job(client)
    assert rep["totals"]["failed"] == 1 and rep["totals"]["moved"] == 0
    assert (root / "old" / "1.flac").exists() and list(outside.iterdir()) == []


def test_cancel_stops_between_files(client: TestClient, root: Path, make_flac, monkeypatch):
    for n in range(1, 7):
        make_flac(root / "old" / f"{n}.flac", tags(title=f"T{n}", track=str(n)))
    real = rs.move_file
    calls = {"n": 0}

    def slow(src, dstp, cancel):  # noqa: ANN001, ANN202
        calls["n"] += 1
        if calls["n"] == 3:
            assert client.post("/api/restructure/cancel").json()["cancelling"] is True
        return real(src, dstp, cancel)

    monkeypatch.setattr(rs, "move_file", slow)
    assert run(client, root).status_code == 202
    rep = wait_job(client)
    assert rep["cancelled"] is True
    t = rep["totals"]
    assert t["moved"] == 3 and t["not_done"] == 3
    assert len([p for p in rels(root) if p.startswith("old/")]) == 3  # the rest is untouched
    assert (root / "old").is_dir()


class Gate:
    """Holds a patched function at its ``at``-th call until released: a deterministic "slow" operation,
    so the test inspects the running job instead of racing a sleep."""

    def __init__(self, at: int = 1) -> None:
        self.at = at
        self.calls = 0
        self.reached = threading.Event()
        self.release = threading.Event()
        self._lock = threading.Lock()

    def wrap(self, real):  # noqa: ANN001, ANN201
        def gated(*a, **k):  # noqa: ANN002, ANN003, ANN202
            with self._lock:
                self.calls += 1
                hold = self.calls == self.at
            if hold:
                self.reached.set()
                assert self.release.wait(30), "the test never released the gate"
            return real(*a, **k)

        return gated


def test_busy_returns_409(client: TestClient, root: Path, make_flac, monkeypatch):
    make_flac(root / "old" / "1.flac", tags())
    gate = Gate()
    monkeypatch.setattr(rs, "move_file", gate.wrap(rs.move_file))
    assert run(client, root).status_code == 202
    assert gate.reached.wait(10)  # the job is running, held at the move
    assert preview(client, root).status_code == 409
    assert client.post("/api/restructure", json={"path": str(root), "template": TPL, "token": "x", "files": ["a"]}).status_code == 409
    gate.release.set()
    wait_job(client)


# ------------------------------------------------------------------ report and history


def test_report_download_and_history_entry(client: TestClient, root: Path, make_flac):
    make_flac(root / "old" / "1.flac", tags())
    (root / "old" / "cover.jpg").write_bytes(b"jpg")
    assert client.get("/api/restructure/report").status_code == 404
    assert run(client, root).status_code == 202
    wait_job(client)
    r = client.get("/api/restructure/report", params={"download": True})
    assert r.headers["content-disposition"].startswith("attachment; filename=")
    rep = r.json()
    assert rep["folder"] == str(root) and rep["template"] == TPL and rep["excluded"]["in_place"] == 0
    assert any(f["to"] == "Rina/Blue/01 One.flac" and f["status"] == "moved" for f in rep["files"])
    hist = client.get("/api/export-history").json()["runs"]
    assert len(hist) == 1 and hist[0]["kind"] == "restructure" and hist[0]["restructured"] == 2
    assert hist[0]["workspace_rel"] == str(root)
    files = client.get(f"/api/export-history/{hist[0]['id']}/files").json()["files"]
    assert {f["label"] for f in files} == {"Spostato"}
    assert {f["dest_path"] for f in files} == {str(root / "Rina/Blue/01 One.flac"), str(root / "Rina/Blue/cover.jpg")}


def test_nothing_to_do_and_rerun_is_empty(client: TestClient, root: Path, make_flac):
    make_flac(root / "old" / "1.flac", tags())
    assert run(client, root).status_code == 202
    wait_job(client)
    again = preview(client, root).json()
    assert again["albums"] == [] and again["totals"]["in_place"] == 1  # idempotent
    r = client.post("/api/restructure", json={"path": str(root), "template": TPL, "token": again["token"], "files": []})
    assert r.status_code == 400


# ------------------------------------------------------------------ the preview is a job


def test_preview_job_lifecycle(client: TestClient, root: Path, make_flac, monkeypatch):
    for n in range(1, 6):
        make_flac(root / "old" / f"{n}.flac", tags(title=f"T{n}", track=str(n)))
    assert client.get("/api/restructure/preview").status_code == 404  # nothing yet
    gate = Gate()  # one read is held, so the scan cannot finish while the test looks at it
    monkeypatch.setattr(rs, "_read_one", gate.wrap(rs._read_one))
    r = start_preview(client, root)
    assert r.status_code == 202 and r.json() == {"started": True}
    st = client.get("/api/restructure").json()
    assert st["running"] and st["phase"] == "scan" and st["has_preview"] is False
    assert client.get("/api/restructure/preview").status_code == 409  # still scanning
    assert gate.reached.wait(10)
    seen = wait_until(lambda: client.get("/api/restructure").json()["done"], 20, 0.02, "scan progress")  # others read meanwhile
    gate.release.set()
    st = wait_idle(client)
    assert seen >= 1 and st["has_preview"] and not st["preview_cancelled"] and st["preview_error"] is None
    pv = client.get("/api/restructure/preview").json()
    assert pv["totals"]["movable"] == 5 and pv["token"]
    # deterministic: a second scan gives the very same plan and token
    again = preview(client, root).json()
    assert again == pv
    # the job's plan is what the run uses (no rescan of the tags)
    monkeypatch.setattr(rs, "_read_one", lambda *a, **k: (_ for _ in ()).throw(AssertionError("tags re-read")))
    r = client.post("/api/restructure", json={"path": str(root), "template": TPL, "token": pv["token"], "files": [f["id"] for a in pv["albums"] for f in a["files"]]})
    assert r.status_code == 202
    assert wait_job(client)["totals"]["moved"] == 5
    assert client.get("/api/restructure/preview").status_code == 404  # a plan is used once


def test_preview_error_is_reported_by_the_job(client: TestClient, root: Path, make_flac, monkeypatch):
    make_flac(root / "a.flac", tags())
    monkeypatch.setattr(rs, "MAX_FILES", 0)
    assert start_preview(client, root).status_code == 202
    st = wait_idle(client)
    assert st["has_preview"] is False and "Troppi file" in st["preview_error"]
    r = client.get("/api/restructure/preview")
    assert r.status_code == 400 and "Troppi file" in r.json()["detail"]
    assert start_preview(client, root, "{album").status_code == 400  # a bad template is refused at once


def test_cancel_during_the_scan(client: TestClient, root: Path, make_flac, monkeypatch):
    for n in range(1, 9):
        make_flac(root / "old" / f"{n}.flac", tags(title=f"T{n}", track=str(n)))
    real = rs._read_one
    calls = {"n": 0}

    def slow(*a, **k):  # noqa: ANN002, ANN003, ANN202
        calls["n"] += 1
        time.sleep(0.2)
        return real(*a, **k)

    monkeypatch.setattr(rs, "_read_one", slow)
    assert start_preview(client, root).status_code == 202
    wait_until(lambda: calls["n"] > 0, 30, 0.01, "the scan to start")
    assert client.post("/api/restructure/cancel").json()["cancelling"] is True
    st = wait_idle(client)
    assert st["preview_cancelled"] is True and st["has_preview"] is False
    assert client.get("/api/restructure/preview").status_code == 404
    assert calls["n"] < 8  # it stopped before reading everything
    assert rels(root) == {f"old/{n}.flac" for n in range(1, 9)}  # read only


def test_start_refused_while_the_preview_job_runs(client: TestClient, root: Path, make_flac, monkeypatch):
    make_flac(root / "old" / "1.flac", tags())
    pv = preview(client, root).json()
    gate = Gate()
    monkeypatch.setattr(rs, "_read_one", gate.wrap(rs._read_one))
    assert start_preview(client, root).status_code == 202
    assert gate.reached.wait(10)  # the scan is running, held at its read
    r = client.post("/api/restructure", json={"path": str(root), "template": TPL, "token": pv["token"], "files": ["old/1.flac"]})
    assert r.status_code == 409
    assert start_preview(client, root).status_code == 409
    # Verifica cartella and export are kept out too
    assert client.post("/api/folder-check", json={"path": str(root)}).status_code == 409
    gate.release.set()
    wait_idle(client)
    assert (root / "old" / "1.flac").exists()


def test_scan_job_shows_in_progress_while_running_move_excludes_scan(client: TestClient, root: Path, make_flac, monkeypatch):
    make_flac(root / "old" / "1.flac", tags())
    pv = preview(client, root).json()
    gate = Gate()
    monkeypatch.setattr(rs, "move_file", gate.wrap(rs.move_file))
    assert client.post("/api/restructure", json={"path": str(root), "template": TPL, "token": pv["token"], "files": ["old/1.flac"]}).status_code == 202
    assert gate.reached.wait(10)
    assert client.get("/api/restructure").json()["phase"] == "move"
    gate.release.set()
    wait_job(client)


def test_in_place_related_files(client, root, make_flac):
    make_album(root, make_flac)
    assert run(client, root, "old/{title}").status_code == 202
    totals = wait_job(client)["totals"]
    assert totals["playlists_rewritten"] == totals["manifests_rewritten"] == 1
    assert "T1.flac" in (root / "old" / "Blue.m3u8").read_text().splitlines()
    assert json.loads((root / "old" / "flacflow.json").read_text())["files"][0]["path"] == "T1.flac"


def test_in_place_partial_playlist(client, root, make_flac):
    make_album(root, make_flac)
    assert run(client, root, "old/{title}", files=["old/1.flac"]).status_code == 202
    assert wait_job(client)["totals"]["playlists_rewritten"] == 1
    lines = (root / "old" / "Blue.m3u8").read_text().splitlines()
    assert [line for line in lines if line.endswith(".flac")] == ["T1.flac", "2.flac", "../other/z.flac"]
