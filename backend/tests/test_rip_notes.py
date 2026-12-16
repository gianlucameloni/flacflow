import os
from zipfile import ZipFile

import pytest
from conftest import hash_tree, wait_loaded
from test_cue_import import SHEET

from flacflow.core import rip_notes
from flacflow.db.models import Workspace

EAC = "Exact Audio Copy V1.6 from 23. October 2020\n\nEAC extraction logfile from 1. January 2021\n"
PRE = SHEET.replace("TRACK 02 AUDIO", "TRACK 02 AUDIO\n    FLAGS DCP PRE")


@pytest.mark.parametrize(("text", "tool", "errors", "clean", "accurate", "unverified"), [
    (EAC + "No errors occurred\nAll tracks accurately ripped", "EAC", False, True, True, False),
    (EAC + "No errors occurred\nSome tracks could not be verified as accurate", "EAC", False, True, False, True),
    (EAC + "No errors occurred\nThere were errors\nAll tracks accurately ripped", "EAC", True, False, False, False),
    ("X Lossless Decoder version 20211018\nXLD extraction logfile from 2021\nNo errors occurred",
     "XLD", False, True, False, False),
    ("Log created by: whipper 0.9.0\nTracks:\nHealth Status: No errors occurred",
     "whipper", False, True, False, False),
    ("dBpoweramp Release 17.7 Digital Audio Extraction Log from Monday\nTrack 1: Error",
     "dBpoweramp", True, False, False, False),
    (EAC + "Title: No errors occurred\nNot all tracks accurately ripped", "EAC", False, False, False, False),
])
def test_explicit_statements_only(text, tool, errors, clean, accurate, unverified):
    assert rip_notes.parse_log("disc.log", text.splitlines()) == rip_notes.Log(
        "disc.log", tool, errors, clean, accurate, unverified
    )


@pytest.mark.parametrize("line", ["REM FLAGS PRE", 'TITLE "FLAGS PRE"', "FLAGS PREVIEW", "FLAGS DCP", "FLAGS PRE ?"])
def test_ignore_ambiguous_flags(line):
    lines = PRE.replace("FLAGS DCP PRE", line).splitlines()
    assert rip_notes.pre_tracks(lines, {"image.flac"}, False) == []


@pytest.mark.parametrize("source", ["Album", "Album/test.cue", "Album.zip"])
def test_album_notes_read_only_and_scoped(source, client, settings, make_flac):
    folder = settings.source / "Album"
    make_flac(folder / "image.flac")
    (folder / "test.cue").write_text(PRE)
    (folder / "other.cue").write_text(PRE.replace('image.flac', 'other.flac'))
    (folder / "disc.log").write_text(EAC + "Secret path\nNo errors occurred\n", encoding="utf-16")
    (folder / "player.log").write_text("Exact Audio Copy V1.6\nAll tracks accurately ripped")
    (settings.source / "outside.log").write_text(EAC)
    if source.endswith(".zip"):
        with ZipFile(settings.source / source, "w") as archive:
            for file in folder.iterdir():
                archive.write(file, file.name)
    before = hash_tree(settings.source)
    result = client.post("/api/workspace/open", json={"path": source})
    assert result.status_code == 202, result.text
    ws = wait_loaded(client)
    assert ws["status"] == "loaded", ws
    album = client.get("/api/albums").json()[0]
    url = f"/api/albums/{album['id']}/rip-notes"
    assert client.get(url).json() == {
        "logs": [{"file": "disc.log", "tool": "EAC", "errors": False, "no_errors": True,
                  "accurate": False, "unverified": False}],
        "cues": [{"file": "test.cue", "pre": [2]}],
        "partial": False,
    }
    assert client.get("/api/albums/88888/rip-notes").status_code == 404
    assert hash_tree(settings.source) == before


def test_reject_unsafe_and_oversized_files(tmp_path, settings):
    ws = Workspace(root_rel="", name="Album")
    other = tmp_path / "outside"
    other.mkdir()
    (other / "disc.log").write_text(EAC)
    folder = settings.source / "Album"
    folder.mkdir()
    (folder / "disc.log").symlink_to(other / "disc.log")
    (folder / "disc").symlink_to(other, target_is_directory=True)
    (folder / "big.log").write_text(EAC + " " * rip_notes.MAX_SHEET_BYTES)
    (folder / "bad.log").write_text(EAC + "\x00")
    if hasattr(os, "mkfifo"):
        os.mkfifo(folder / "pipe.log")
    assert rip_notes.collect(settings, ws, "Album", ["Album/disc/audio.flac"]) == rip_notes.Report(partial=True)
    assert rip_notes.collect(settings, ws, "../outside", []) == rip_notes.Report(partial=True)


def test_file_budget(settings):
    for i in range(10):
        (settings.source / f"{i}.log").write_text(EAC)
    result = rip_notes.collect(settings, Workspace(root_rel="", name="Disc"), "", [])
    assert result.partial and len(result.logs) == rip_notes.MAX_FILES

def test_multidisc_uses_disc_relative_names(settings):
    ws = Workspace(root_rel="Rips", name="Rips")
    for disc in ("CD1", "CD2"):
        folder = settings.source / "Rips" / disc
        folder.mkdir(parents=True)
        (folder / "test.cue").write_text(PRE)
        (folder / "rip.log").write_text(EAC)
    result = rip_notes.collect(settings, ws, "Rips", ["Rips/CD1/image.flac", "Rips/CD2/other.flac"])
    assert [log.file for log in result.logs] == ["CD1/rip.log", "CD2/rip.log"]
    assert result.cues == [rip_notes.Cue("CD1/test.cue", [2])]
