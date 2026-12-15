import subprocess
import threading
from pathlib import Path

import pytest
from mutagen.flac import FLAC

from flacflow.core import cueimport
from flacflow.core.export.mp3_encoder import ProcessRegistry

SHEET = '''PERFORMER "Test Artist"
TITLE "Test Album"
FILE "image.flac" WAVE
  TRACK 01 AUDIO
    TITLE "First"
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    TITLE "Second"
    INDEX 00 00:00:06
    INDEX 01 00:00:07
'''


def pcm(path: Path) -> bytes:
    return subprocess.check_output([
        "flac", "--silent", "--decode", "--stdout", "--force-raw-format",
        "--endian=little", "--sign=signed", str(path),
    ])


def test_cue_splits_at_exact_samples_and_preserves_input(tmp_path, make_flac):
    image = make_flac(tmp_path / "image.flac")
    original = image.read_bytes()
    sheet_path = tmp_path / "test.cue"
    sheet_path.write_text(SHEET, encoding="utf-8")
    sheet = cueimport.inspect_sheet(sheet_path)
    stage = tmp_path / "stage"
    stage.mkdir()
    done = []
    cueimport.split(sheet, cueimport.read_image(sheet), stage, ProcessRegistry(), threading.Event(), done.append)
    first, second = sorted(stage.glob("*.flac"))
    source_pcm = pcm(image)
    split_byte = 7 * 588 * (FLAC(image).info.bits_per_sample // 8) * FLAC(image).info.channels
    assert pcm(first) == source_pcm[:split_byte]
    assert pcm(second) == source_pcm[split_byte:]
    assert FLAC(first)["title"] == ["First"]
    assert FLAC(second)["tracknumber"] == ["2"]
    assert FLAC(second)["albumartist"] == ["Test Artist"]
    assert image.read_bytes() == original
    assert sheet_path.read_text() == SHEET
    assert done == [1, 2]


@pytest.mark.parametrize(("old", "new"), [
    ('"image.flac"', '"../image.flac"'),
    ('  TRACK 02', 'FILE "second.flac" WAVE\n  TRACK 02'),
    ('00:00:07', '00:00:75'),
    ('INDEX 01 00:00:07', 'PREGAP 00:00:07'),
    ('INDEX 01 00:00:00', 'INDEX 01 00:00:01'),
    ('INDEX 01 00:00:07', 'INDEX 00 00:00:07'),
])
def test_invalid_cue_is_rejected(tmp_path, old, new):
    (tmp_path / "image.flac").touch()
    path = tmp_path / "test.cue"
    path.write_text(SHEET.replace(old, new), encoding="utf-8")
    with pytest.raises(cueimport.CueError):
        cueimport.inspect_sheet(path)


@pytest.mark.parametrize("encoding", ["cp932", "utf-16"])
def test_import_legacy_cue(tmp_path, encoding):
    (tmp_path / "image.flac").touch()
    path = tmp_path / "test.cue"
    sheet = 'REM DATE 2026\nREM GENRE "City Pop"\nCATALOG 1234567890123\n' + SHEET.replace(
        'TITLE "First"', 'TITLE "春の歌"\n    ISRC JPABC1234567\n    INDEX 00 00:00:00'
    ).replace("INDEX 01 00:00:00", "INDEX 01 00:00:01")
    path.write_bytes(sheet.encode(encoding))
    parsed = cueimport.inspect_sheet(path)
    assert parsed.tracks[0].title == "春の歌"
    assert parsed.tracks[0].isrc == "JPABC1234567"
    assert parsed.metadata == {"DATE": "2026", "GENRE": "City Pop", "BARCODE": "1234567890123"}
    assert parsed.encoding_guess == ("cp932" if encoding == "cp932" else None)
