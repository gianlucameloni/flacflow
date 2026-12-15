"""Work and movement metadata is independent of grouping and remains local to each destination."""

import pytest
from conftest import hash_tree
from mutagen.flac import FLAC
from mutagen.id3 import GRP1, ID3, TIT1
from mutagen.mp4 import MP4
from test_audition import request_for
from test_export import open_ws, plan, run_export
from test_export_opus_aac_playlists import put_profile
from test_rules import album, run, track
from test_tag_frames import _silence

from flacflow.core.convert import _id3_to_tags
from flacflow.core.export.artist_tags import destination_tags
from flacflow.core.export.id3 import build_id3, write_id3
from flacflow.core.export.lossy_encoder import atoms_to_tags, write_mp4_tags
from flacflow.core.export.profiles import Mp3Config
from flacflow.core.export.verify import _verify_id3, _verify_mp4_meta
from flacflow.core.intl_compose import DEFAULT_FORMAT
from flacflow.core.lossy import read_lossy
from flacflow.core.providers import SEED_COMMON
from flacflow.core.restructure import read_audio_tags
from flacflow.core.structure_tags import wanted_tags

FIELDS = {"WORK": ["Suite"], "MOVEMENT": ["Allegro"], "MOVEMENTNUMBER": ["2"], "GROUPING": ["Score"]}


@pytest.mark.parametrize("version", ["2.3", "2.4"])
def test_work_mp3(tmp_path, version):
    path = _silence(tmp_path / "score.mp3", "libmp3lame")
    write_id3(path, build_id3(FIELDS, None, version), version)
    frames = ID3(path)
    assert str(frames["TIT1"]) == "Score" and str(frames["TXXX:WORK"]) == "Suite"
    assert str(frames["MVNM"]) == "Allegro" and str(frames["MVIN"]) == "2"
    assert _verify_id3(path, FIELDS, None, version, False) == (True, None)
    assert read_audio_tags(path, "mp3") == _id3_to_tags(frames)[0] == FIELDS


def test_separate_apple_grouping(tmp_path):
    path = _silence(tmp_path / "apple.mp3", "libmp3lame")
    frames = ID3()
    frames.add(TIT1(encoding=3, text=["Suite"]))
    frames.add(GRP1(encoding=3, text=["Score"]))
    write_id3(path, frames)
    assert _id3_to_tags(frames)[0] == read_audio_tags(path, "mp3") == {"WORK": ["Suite"], "GROUPING": ["Score"]}


@pytest.mark.parametrize("codec", ["alac", "aac"])
def test_work_mp4(tmp_path, codec):
    path = _silence(tmp_path / "score.m4a", codec)
    write_mp4_tags(path, FIELDS, None)
    f = MP4(path)
    assert f["©grp"] == ["Score"] and f["©wrk"] == ["Suite"]
    assert f["©mvn"] == ["Allegro"] and f["©mvi"] == [2] and "©mvc" not in f
    assert _verify_mp4_meta(f, FIELDS, None) == (True, None)
    assert atoms_to_tags(f.tags) == FIELDS
    explicit = {**FIELDS, "MOVEMENTNUMBER": ["II"], "MOVEMENTTOTAL": ["3"]}
    write_mp4_tags(path, explicit, None)
    assert atoms_to_tags(MP4(path).tags) == explicit


def test_parse_only_explicit_movement_with_no_existing_fields():
    assert not any(rule["type"] == "parse_work_movement" for rule in SEED_COMMON)
    source = {"TITLE": ["Suite: II. Allegro"], "GROUPING": ["Score"]}
    ctx = album(track(1, source))
    result = run("parse_work_movement", ctx)
    assert result.tracks[0].tags == {**source, **FIELDS, "MOVEMENTNUMBER": ["II"]}
    assert ctx.tracks[0].tags == source
    for extra in ({"work": ["Other"]}, {"MOVEMENT": ["Part"]}, {"MOVEMENTNUMBER": ["3"]},
                  {"TITLE": ["Score: Theme"]}, {"TITLE": ["A: B: 1. Cue"]}, {"TITLE": ["Suite: IIII. Intro"]},
                  {"TITLE": ["Suite: 2. Outro", "Second"]}, {"TITLE": ["Suite: 0. Cue"]}):
        tags = {**source, **extra}
        assert run("parse_work_movement", album(track(1, tags))).tracks[0].tags == tags


def test_compose_when_unambiguous_with_no_inferred_number():
    cfg = Mp3Config(compose_work_title=True)
    for extra, title in (({"MOVEMENTNUMBER": []}, "Suite: Allegro"), ({"MOVEMENT": ["II. Allegro"]}, "Suite: II. Allegro"),
                         ({"WORK": ["One", "Two"]}, "Track"), ({"MOVEMENT": []}, "Track")):
        source = {**FIELDS, "TITLE": ["Track"], **extra}
        assert destination_tags(source, cfg, DEFAULT_FORMAT)["TITLE"] == [title]
        assert wanted_tags(source, cfg)["TITLE"] == [title]
        assert source["TITLE"] == ["Track"]


def test_master_and_dap_preview_match_files(client, library, settings):
    open_ws(client)
    before = hash_tree(library)
    profile = put_profile(client, flac={}, mp3={"compose_work_title": True, "intl_titles": "off"})
    req = request_for(plan(client, profile=profile), "flac")
    values = {**FIELDS, "TITLE": ["Track"]}
    edit = client.patch("/api/tracks/tags", json={"track_ids": [req["track_id"]], "ops": [
        {"op": "set", "key": k, "values": v} for k, v in values.items()
    ]})
    assert edit.status_code == 200
    pl = plan(client, profile=profile)
    for dest in ("flac", "mp3"):
        response = client.post("/api/export/plan/tags", json={**req, "token": pl["token"], "destination": dest})
        assert response.status_code == 200
        data = response.json()
        assert data["scrobble"]["composed"] == (["TITLE"] if dest == "mp3" else [])
        assert {k.upper(): v for k, v in data["tags"].items()}["TITLE"] == (["Suite: 2. Allegro"] if dest == "mp3" else ["Track"])
    assert run_export(client, pl)["status"] == "done"
    checked = set()
    for item in pl["items"]:
        if item["track_id"] != req["track_id"]:
            continue
        dest = item["destination"]
        checked.add(dest)
        if dest == "flac":
            actual = dict(FLAC(settings.export_flac / item["path"]))
            expected = values
        else:
            _, actual, _ = read_lossy(settings.export_mp3 / item["path"])
            expected = {**values, "TITLE": ["Suite: 2. Allegro"]}
        assert {k.upper(): v for k, v in actual.items()}.items() >= expected.items()
        assert "MOVEMENTTOTAL" not in {k.upper() for k in actual}
    assert checked == {"flac", "mp3"} and hash_tree(library) == before


def test_parse_common_rule_preview_and_undo(client, library):
    open_ws(client)
    album_id = client.get("/api/albums").json()[0]["id"]
    url = f"/api/albums/{album_id}/tracks"
    first = client.get(url).json()["tracks"][0]
    assert client.patch("/api/tracks/tags", json={"track_ids": [first["id"]], "ops": [
        {"op": "set", "key": "TITLE", "values": ["Suite: 2. Allegro"]},
    ]}).status_code == 200
    before = client.get(url).json()["tracks"][0]["tags"]
    rule = client.post("/api/rules", json={"provider_id": None, "type": "parse_work_movement", "params": {}}).json()
    selection = {"album_ids": [album_id]}
    preview = client.post("/api/pipeline/preview", json={**selection, "trace": True}).json()
    assert any(step["rule_id"] == rule["id"] for step in preview["albums"][0]["rule_trace"])
    assert client.get(url).json()["tracks"][0]["tags"] == before
    assert client.post("/api/pipeline/apply", json={**selection, "token": preview["token"]}).status_code == 200
    after = client.get(url).json()["tracks"][0]["tags"]
    assert after["WORK"] == ["Suite"] and after["MOVEMENTNUMBER"] == ["2"] and after["MOVEMENT"] == ["Allegro"]
    assert after["TITLE"] == ["Suite: 2. Allegro"] and "MOVEMENTTOTAL" not in after
    assert client.post("/api/workspace/undo").status_code == 200
    assert client.get(url).json()["tracks"][0]["tags"] == before
