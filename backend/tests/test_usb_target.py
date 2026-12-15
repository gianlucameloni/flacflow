"""Portable player profile projection and verification against actual written files."""
import base64
import hashlib
import io
import random

import pytest
from conftest import hash_tree, jpeg_bytes
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from PIL import Image
from pydantic import ValidationError
from test_audition import request_for
from test_export import open_ws, plan, run_export
from test_export_opus_aac_playlists import needs_aac, needs_opus, put_profile
from test_structure_tags import set_profile

from flacflow.core.export.images import prepare
from flacflow.core.export.profiles import DestinationConfig
from flacflow.core.export.targets import path_issues

TAGS = [("TITLE", "春の歌"), ("ALBUM", "Live"), ("ARTIST", "Band"), ("DATE", "2010"), ("TRACKNUMBER", "1")]


def test_usb_matches_preview_and_keeps_folder_art_full_size(client, settings, make_flac):
    buffer = io.BytesIO()
    raw = random.Random(42).randbytes(1024 * 768 * 3)
    Image.frombytes("RGB", (1024, 768), raw).save(buffer, "JPEG", quality=94, progressive=True)
    data = buffer.getvalue()
    make_flac(settings.source / "Acquisti/Live/01.flac", TAGS, data)
    open_ws(client)
    before = hash_tree(settings.source)
    cfg = {"usb": {"max_px": 600, "max_kib": 16, "depth": 1}, "cover_jpg": True}
    profile = put_profile(client, flac=cfg, mp3={**cfg, "folder_cover": {"mode": "max", "max_px": 900}})
    pl = plan(client, profile=profile, raw=True)
    assert pl["ok"] and any(w["code"] == "plan.usb_summary" for w in pl["warnings"])
    for item in pl["items"]:
        assert any(w["code"] == "plan.usb_depth" for w in item["warnings"])
        response = client.post("/api/export/plan/tags", json=request_for(pl, item["destination"]))
        assert response.status_code == 200 and response.json()["usb"] == item["usb"]
    run = run_export(client, pl)
    assert run["totals"]["verified"] == 4, run
    for item in pl["items"]:
        dest = item["destination"]
        root = settings.default_base(dest)
        path = root / item["path"]
        actual = FLAC(path).pictures[0].data if dest == "flac" else ID3(path).getall("APIC")[0].data
        image = Image.open(io.BytesIO(actual))
        assert image.mode == "RGB" and image.format == "JPEG" and not image.info.get("progressive")
        assert image.width <= 600 and len(actual) <= 16 * 1024
        assert item["usb"]["images"] == [{"width": image.width, "height": image.height,
                                          "sha256": hashlib.sha256(actual).hexdigest(), "bytes": len(actual)}]
        full = (path.parent / "cover.jpg").read_bytes()
        cover = next(c for c in pl["covers"] if c["destination"] == dest)
        assert cover["artwork"]["sha256"] == hashlib.sha256(full).hexdigest()
        assert Image.open(io.BytesIO(full)).width == (1024 if dest == "flac" else 900)
        if dest == "flac":
            assert full == data
    assert before == hash_tree(settings.source)


def test_usb_is_opt_in_and_does_not_upscale():
    legacy = DestinationConfig(cover_mode="max", cover_max_px=500, jpeg_quality=82)
    assert legacy.usb is None and legacy.embedded_options() == legacy.folder_options()
    source = io.BytesIO()
    Image.new("RGBA", (90, 60), (0, 0, 0, 0)).save(source, "PNG")
    opts = DestinationConfig(usb={}).embedded_options()
    old = prepare(source.getvalue(), "image/png", legacy.embedded_options(), "test-png")
    assert old.data == source.getvalue()
    converted = prepare(source.getvalue(), "image/png", opts, "test-png")
    image = Image.open(io.BytesIO(converted.data))
    assert image.size == (90, 60) and image.getpixel((1, 1)) == (255, 255, 255)
    assert converted.mime == "image/jpeg"
    for key in ("max_px", "max_kib", "depth", "path_bytes"):
        with pytest.raises(ValidationError):
            DestinationConfig(usb={key: 0})


def test_usb_path_checks_use_normalized_relative_bytes_and_flag_device_names():
    limits = DestinationConfig(usb={"path_bytes": 32, "depth": 1}).usb
    assert not path_issues("Music/Title.flac", limits)
    issues = path_issues("CON/Live/" + "春" * 8 + ".mp3", limits)
    assert {w.code for w in issues} == {"plan.usb_path", "plan.usb_name", "plan.usb_depth"}


def test_folder_art_change_invalidates_usb_preview(client, settings, make_flac):
    source = make_flac(settings.source / "Acquisti/Live/01.flac", TAGS)
    art = source.parent / "cover.jpg"
    art.write_bytes(jpeg_bytes((200, 150, 100)))
    open_ws(client)
    profile = put_profile(client, flac={"usb": {}, "cover_jpg": True, "verify": False})
    pl = plan(client, ["flac"], profile=profile, raw=True)
    assert pl["items"][0]["usb"]["images"] == []
    assert any(w["code"] == "plan.usb_missing" for w in pl["items"][0]["warnings"])
    assert any(w["code"] == "plan.usb_unverified" for w in pl["warnings"])
    art.write_bytes(jpeg_bytes((20, 15, 10)))
    assert client.post("/api/export/plan/tags", json=request_for(pl, "flac")).status_code == 409


def test_shared_folder_conflicts_only_on_different_effective_options(client, settings, make_flac):
    make_flac(settings.source / "Acquisti/Live/01.flac", TAGS, jpeg_bytes())
    open_ws(client)
    cfg = {"usb": {}, "cover_jpg": True, "base_path": str(settings.export_mp3)}
    profile = put_profile(client, flac=cfg, mp3={**cfg, "folder_cover": {"mode": "max", "max_px": 900}})
    pl = plan(client, profile=profile, raw=True)
    assert not pl["ok"]
    assert all(c["errors"][0]["code"] == "plan.folder_conflict" for c in pl["covers"])
    profile = put_profile(client, mp3={"folder_cover": {"mode": "source"}})
    pl = plan(client, profile=profile, raw=True)
    assert pl["ok"] and sum(c["shared"] for c in pl["covers"]) == 1


@pytest.mark.parametrize("codec", [pytest.param("opus", marks=needs_opus), pytest.param("aac", marks=needs_aac), "alac"])
def test_usb_phone_cover_verification(client, settings, make_flac, codec):
    make_flac(settings.source / "Acquisti/Live/01.flac", TAGS, jpeg_bytes())
    open_ws(client)
    cfg = {"enabled": True, "base_path": str(settings.export_mp3), "usb": {}, "codec": codec}
    profile = put_profile(client, opus=cfg)
    pl = plan(client, ["opus"], profile=profile, raw=True)
    assert pl["ok"]
    item = pl["items"][0]
    run = run_export(client, pl)
    assert run["totals"]["verified"] == 1
    path = settings.export_mp3 / item["path"]
    if codec == "opus":
        actual = Picture(base64.b64decode(OggOpus(path)["metadata_block_picture"][0])).data
    else:
        actual = MP4(path)["covr"][0]
    assert hashlib.sha256(actual).hexdigest() == item["usb"]["images"][0]["sha256"]


def test_usb_lite_retains_all_pictures_with_separate_budgets(client, settings, make_flac):
    source = make_flac(settings.source / "Acquisti/Live/01.flac", TAGS, jpeg_bytes())
    audio = FLAC(source)
    back = Picture()
    back.type, back.mime = 4, "image/png"
    buf = io.BytesIO()
    Image.new("RGB", (800, 700), "red").save(buf, "PNG")
    back.data = buf.getvalue()
    audio.add_picture(back)
    audio.save()
    open_ws(client)
    profile = set_profile(client, settings, opus={"base_path": str(settings.export_mp3)},
                          flac_lite={"base_path": str(settings.export_flac), "usb": {"max_px": 400}})
    pl = plan(client, ["flac_lite"], profile=profile, raw=True)
    item = pl["items"][0]
    assert any(w["code"] == "plan.usb_multiple" for w in item["warnings"])
    run = run_export(client, pl)
    assert run["totals"]["verified"] == 1
    images = FLAC(settings.export_flac / item["path"]).pictures
    assert len(images) == 2 and images[1].mime == "image/jpeg" and images[1].width == 400
    assert [hashlib.sha256(i.data).hexdigest() for i in images] == [i["sha256"] for i in item["usb"]["images"]]


def test_usb_invalid_folder_art_blocks_export(client, settings, make_flac):
    source = make_flac(settings.source / "Acquisti/Live/01.flac", TAGS)
    art = source.parent / "cover.jpg"
    art.write_bytes(jpeg_bytes())
    open_ws(client)
    profile = put_profile(client, flac={"usb": {}, "cover_jpg": True})
    art.write_bytes(b"bad")
    pl = plan(client, ["flac"], profile=profile, raw=True)
    assert not pl["ok"] and pl["covers"][0]["errors"][0]["code"] == "plan.usb_invalid"
