"""The failure branches of the output verifiers (``core/export/verify.py``).

The verifier is the last check before the cleanup step may delete the sources, so each way an exported
file can differ from what was meant (format, channels, MD5, duration, tags, cover) has to be reported.
"""

from __future__ import annotations

import dataclasses
import subprocess
from pathlib import Path

import pytest
from conftest import jpeg_bytes, txt
from mutagen.flac import FLAC
from test_flac_lite_media_servers import COVER, hires, lite, write

from flacflow.core import tags as T
from flacflow.core.export import lossy_encoder
from flacflow.core.export.flac_lite import LiteDecision
from flacflow.core.export.flac_writer import PictureSpec
from flacflow.core.export.images import PreparedImage
from flacflow.core.export.lossy_encoder import write_lossy
from flacflow.core.export.profiles import OpusConfig
from flacflow.core.export.verify import verify_alac, verify_flac_lite

needs_alac = pytest.mark.skipif(lossy_encoder.encoder_missing("alac") is not None, reason="ffmpeg without alac")


# ------------------------------------------------------------------ FLAC ridotto (re-encoded file)


@pytest.fixture
def converted(tmp_path):
    """A 96 kHz / 24 bit source re-encoded to 48 kHz / 16 bit, and what the verifier is told about it."""
    src = hires(tmp_path / "s.flac", 96000, 24)
    dest = tmp_path / "o.flac"
    d, tags = write(src, dest, lite(), 96000, 24)
    assert d.convert
    return dest, tags, d, float(FLAC(src).info.length)


def test_lite_ok_baseline(converted):
    dest, tags, d, dur = converted
    assert verify_flac_lite(Path("unused"), dest, tags, [], COVER, d, dur, 2) == (True, None)


def test_lite_wrong_depth_is_reported(converted):
    dest, tags, d, dur = converted
    ok, msg = verify_flac_lite(Path("unused"), dest, tags, [], COVER, dataclasses.replace(d, depth=24), dur, 2)
    assert not ok and "Profondità" in txt(msg)


def test_lite_wrong_channels_are_reported(converted):
    dest, tags, d, dur = converted
    ok, msg = verify_flac_lite(Path("unused"), dest, tags, [], COVER, d, dur, 1)  # the source was mono
    assert not ok and "Canali" in txt(msg)


def test_lite_duration_off_is_reported(converted):
    dest, tags, d, dur = converted
    ok, msg = verify_flac_lite(Path("unused"), dest, tags, [], COVER, d, dur + 5.0, 2)
    assert not ok and "Durata" in txt(msg)


def test_lite_missing_md5_is_reported(converted):
    dest, tags, d, dur = converted
    raw = bytearray(dest.read_bytes())
    # "fLaC" + block header (4) + STREAMINFO: the 16-byte audio MD5 is its last field (bytes 18..34)
    assert raw[:4] == b"fLaC"
    raw[4 + 4 + 18 : 4 + 4 + 34] = bytes(16)
    dest.write_bytes(bytes(raw))
    ok, msg = verify_flac_lite(Path("unused"), dest, tags, [], COVER, d, dur, 2)
    assert not ok and "MD5" in txt(msg)


def test_lite_missing_picture_is_reported(converted):
    dest, tags, d, dur = converted
    pic = PictureSpec(data=jpeg_bytes(), mime="image/jpeg", pic_type=3, description="")
    ok, msg = verify_flac_lite(Path("unused"), dest, tags, [pic], COVER, d, dur, 2)  # a picture was expected, none was written
    assert not ok and "Immagini" in txt(msg)


# ------------------------------------------------------------------ ALAC


@pytest.fixture
def alac(tmp_path):
    """A 44.1 kHz / 16 bit stereo source and its ALAC copy."""
    src = tmp_path / "a.flac"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=500:duration=0.3:sample_rate=44100",
         "-ac", "2", "-c:a", "flac", str(src)],
        check=True,
    )
    tags: T.Tags = {"TITLE": ["x"]}
    img = PreparedImage(jpeg_bytes(), "image/jpeg", 64, 64)
    out = tmp_path / "o.m4a"
    write_lossy(src, out, tags, img, OpusConfig(codec="alac"), 44100, 2, bit_depth=16)
    return src, out, tags, img


def _reduced(rate: int = 44100, depth: int = 16) -> LiteDecision:
    """A decision that says the track was reduced (the format checks apply instead of the PCM comparison)."""
    return LiteDecision(rate=rate, depth=depth, resample=True, reduce_depth=False)


@needs_alac
def test_alac_reduced_ok_baseline(alac):
    src, out, tags, img = alac
    assert verify_alac(src, out, tags, img, _reduced(), 0.3, 2) == (True, None)


@needs_alac
@pytest.mark.parametrize(
    ("kw", "word"),
    [
        ({"decision": _reduced(rate=48000)}, "Frequenza"),
        ({"decision": _reduced(depth=24)}, "Profondità"),
        ({"channels": 1}, "Canali"),
        ({"duration": 9.0}, "Durata"),
    ],
)
def test_alac_reduced_format_checks(alac, kw, word):
    src, out, tags, img = alac
    ok, msg = verify_alac(src, out, tags, img, kw.get("decision", _reduced()), kw.get("duration", 0.3), kw.get("channels", 2))
    assert not ok and word in txt(msg)


@needs_alac
def test_alac_cover_missing_and_different(alac, tmp_path):
    src, out, tags, img = alac
    bare = tmp_path / "bare.m4a"
    write_lossy(src, bare, tags, None, OpusConfig(codec="alac"), 44100, 2, bit_depth=16)
    ok, msg = verify_alac(src, bare, tags, img, _reduced(), 0.3, 2)  # a cover was expected, none was written
    assert not ok and "Copertina" in txt(msg)
    other = PreparedImage(jpeg_bytes() + b"\x00", "image/jpeg", 64, 64)
    ok, msg = verify_alac(src, out, tags, other, _reduced(), 0.3, 2)  # another cover than the written one
    assert not ok and "copertina" in txt(msg).lower()
