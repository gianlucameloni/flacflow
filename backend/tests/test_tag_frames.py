"""Standard ID3 frames and MP4 atoms for sort, compilation, original date and MusicBrainz tags;
ID3v2.3 dates in TYER/TDAT instead of the v2.4-only TDRC."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from mutagen.id3 import ID3
from mutagen.mp4 import MP4

from flacflow.core.compare.tagscmp import read_tags
from flacflow.core.export.id3 import build_id3, write_id3
from flacflow.core.export.lossy_encoder import atoms_to_tags, build_mp4_atoms, write_mp4_tags
from flacflow.core.export.verify import _verify_id3, _verify_mp4_meta
from flacflow.core.restructure import _id3_to_tags

TAGS = {
    "TITLE": ["Something"],
    "ARTIST": ["The Beatles"],
    "ARTISTSORT": ["Beatles, The"],
    "ALBUMARTISTSORT": ["Beatles, The"],
    "COMPILATION": ["1"],
    "DATE": ["2009-12-09"],
    "ORIGINALDATE": ["1969-09-26"],
    "BPM": ["120"],
    "MUSICBRAINZ_ALBUMID": ["album-id"],
    "MUSICBRAINZ_TRACKID": ["track-id"],
    "TRACKNUMBER": ["1"],
    "TRACKTOTAL": ["13"],
    "CUSTOM": ["kept as TXXX"],
}


def _silence(path: Path, codec: str) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                    "-t", "0.5", "-c:a", codec, str(path)], check=True)  # fmt: skip
    return path


def _raw_frame_ids(path: Path) -> set[str]:
    return {k.split(":")[0] for k in ID3(path, translate=False)}


@pytest.mark.parametrize("version", ["2.3", "2.4"])
def test_id3_standard_frames(tmp_path, version):
    p = _silence(tmp_path / "t.mp3", "libmp3lame")
    write_id3(p, build_id3(TAGS, None, version), version)
    ids = _raw_frame_ids(p)
    assert {"TSOP", "TSO2", "TCMP", "TBPM", "UFID"} <= ids
    if version == "2.3":
        assert {"TYER", "TDAT", "TORY"} <= ids and not ids & {"TDRC", "TDOR"}
        raw = ID3(p, translate=False)
        assert str(raw["TYER"]) == "2009" and str(raw["TDAT"]) == "0912"
    else:
        assert {"TDRC", "TDOR"} <= ids and not ids & {"TYER", "TDAT", "TORY"}
    got = ID3(p)
    assert got["TXXX:MusicBrainz Album Id"].text == ["album-id"]
    assert got["UFID:http://musicbrainz.org"].data == b"track-id"
    assert got["TXXX:CUSTOM"].text == ["kept as TXXX"]
    assert not any(k.startswith("TXXX:ARTISTSORT") or k.startswith("TXXX:COMPILATION") for k in got)
    assert _verify_id3(p, TAGS, None, version, False) == (True, None)
    # the readers map the frames back to the same field names
    back = _id3_to_tags(read_tags(p, "mp3")["frames"])
    assert back["ARTISTSORT"] == ["Beatles, The"] and back["MUSICBRAINZ_ALBUMID"] == ["album-id"]
    assert back["DATE"][0].startswith("2009") and back["COMPILATION"] == ["1"]


def test_id3_v23_year_only_and_free_text_dates():
    v23 = build_id3({"DATE": ["2009"], "ORIGINALYEAR": ["1969"]}, None, "2.3")
    assert str(v23["TYER"]) == "2009" and "TDAT" not in v23 and str(v23["TORY"]) == "1969"
    odd = build_id3({"DATE": ["circa 2009"], "ORIGINALDATE": ["late sixties"]}, None, "2.3")
    assert str(odd["TYER"]) == "2009" and odd["TXXX:DATE"].text == ["circa 2009"]
    assert odd["TXXX:ORIGINALDATE"].text == ["late sixties"] and "TORY" not in odd


def test_mp4_atoms_round_trip(tmp_path):
    atoms = build_mp4_atoms(TAGS)
    assert atoms["soar"] == ["Beatles, The"] and atoms["soaa"] == ["Beatles, The"]
    assert atoms["cpil"] == [True] and atoms["tmpo"] == [120]
    assert "----:com.apple.iTunes:MusicBrainz Track Id" in atoms
    assert not any(k.endswith(":ARTISTSORT") or k.endswith(":COMPILATION") for k in atoms)
    p = _silence(tmp_path / "t.m4a", "aac")
    write_mp4_tags(p, TAGS, None)
    f = MP4(p)
    assert _verify_mp4_meta(f, TAGS, None) == (True, None)
    back = atoms_to_tags(f.tags)
    assert back["COMPILATION"] == ["1"] and back["BPM"] == ["120"]
    assert back["MUSICBRAINZ_TRACKID"] == ["track-id"] and back["ARTISTSORT"] == ["Beatles, The"]


def test_mp4_non_numeric_bpm_and_compilation_stay_freeform():
    atoms = build_mp4_atoms({"BPM": ["fast"], "COMPILATION": ["yes"]})
    assert "tmpo" not in atoms and "cpil" not in atoms
    assert "----:com.apple.iTunes:BPM" in atoms and "----:com.apple.iTunes:COMPILATION" in atoms


@pytest.mark.parametrize("codec", ["aac", "alac"])
def test_compilation_false_and_webp_cover(tmp_path, codec):
    import io

    from PIL import Image

    from flacflow.core.export.images import PreparedImage

    buf = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buf, "WEBP")
    cover = PreparedImage(buf.getvalue(), "image/webp", 4, 4)
    tags = {"COMPILATION": ["0"]}
    path = _silence(tmp_path / "test.m4a", codec)
    write_mp4_tags(path, tags, cover)
    audio = MP4(path)
    assert audio["cpil"] is False
    assert bytes(audio["covr"][0]).startswith(b"\xff\xd8")
    assert _verify_mp4_meta(audio, tags, cover) == (True, None)


def test_folder_check_reads_id3_totals_and_full_date(tmp_path):
    from flacflow.core.convert import _id3_to_tags as read_source_id3
    from flacflow.core.folder_check import missing_tags

    path = _silence(tmp_path / "test.mp3", "libmp3lame")
    tags = {**TAGS, "DISCNUMBER": ["1"], "DISCTOTAL": ["2"]}
    write_id3(path, build_id3(tags, None, "2.3"), "2.3")
    assert missing_tags(path, "mp3", ["TRACKTOTAL", "DISCTOTAL"]) == []
    raw = ID3(path, translate=False)
    decoded, _ = read_source_id3(raw)
    for key in ("DATE", "MUSICBRAINZ_TRACKID", "MUSICBRAINZ_ALBUMID"):
        assert decoded[key] == TAGS[key]
