import json

import pytest
from conftest import hash_tree
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from test_alac_checksums_hooks import hires, needs_alac, put
from test_audition import request_for
from test_export import open_ws, plan, run_export
from test_export_opus_aac_playlists import hist_rows, needs_aac, needs_opus, put_profile

from flacflow.core.convert import _finish
from flacflow.core.export.lossy_encoder import atoms_to_tags
from flacflow.core.lossy import read_lossy

URL = "/api/export/plan/tags"


def test_planned_tags_follow_profile_and_reject_stale_requests(client, library, settings):
    open_ws(client)
    before = hash_tree(library)
    profile = put_profile(client, flac={"intl_titles": "compose"}, mp3={"intl_titles": "off"})
    pl = plan(client, profile=profile)
    old = request_for(pl, "flac")
    edit = client.patch("/api/tracks/tags", json={"track_ids": [old["track_id"]], "ops": [
        {"op": "set", "key": "TITLE", "values": ["風"]},
        {"op": "set", "key": "TITLE_INTL", "values": ["Wind"]},
    ]})
    assert edit.status_code == 200, edit.text
    assert client.post(URL, json=old).status_code == 409
    pl = plan(client, profile=profile)
    previews = {}
    for dest, title in (("flac", "風 (Wind)"), ("mp3", "風")):
        body = {**old, "token": pl["token"], "destination": dest}
        r = client.post(URL, json=body)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["gain_pending"] is False
        tags = {k.upper(): v for k, v in data["tags"].items()}
        assert tags["TITLE"] == [title]
        assert "TITLE_INTL" not in tags
        assert data["scrobble"] == {"missing": [], "composed": ["TITLE"] if dest == "flac" else []}
        previews[dest] = tags
    for changes in ({"destination": "opus"}, {"track_id": -1}):
        assert client.post(URL, json={**body, **changes}).status_code == 409
    assert not hist_rows(client)
    assert run_export(client, pl)["status"] == "done"
    for item in pl["items"]:
        if item["track_id"] != old["track_id"]:
            continue
        dest = item["destination"]
        if dest == "flac":
            actual = dict(FLAC(settings.export_flac / item["path"]))
        else:
            _, actual, _ = read_lossy(settings.export_mp3 / item["path"])
        assert {k.upper(): v for k, v in actual.items()} == previews[dest]
    assert before == hash_tree(library)


def test_scrobble_check_reports_missing_artist_and_ignores_ordinary_parentheses(client, library):
    open_ws(client)
    profile = put_profile(client, flac={"intl_titles": "compose"})
    body = request_for(plan(client, ["flac"], profile=profile), "flac")
    edit = client.patch("/api/tracks/tags", json={"track_ids": [body["track_id"]], "ops": [
        {"op": "remove", "key": "ARTIST"},
        {"op": "set", "key": "TITLE", "values": ["Wind (Live)"]},
        {"op": "set", "key": "TITLE_INTL", "values": ["wind (live)"]},
        {"op": "set", "key": "ALBUM", "values": ["春"]},
        {"op": "set", "key": "ALBUM_INTL", "values": ["Spring"]},
    ]})
    assert edit.status_code == 200, edit.text
    current_plan = plan(client, ["flac"], profile=profile)
    result = client.post(URL, json={**body, "token": current_plan["token"]})
    assert result.status_code == 200, result.text
    assert result.json()["scrobble"] == {"missing": ["ARTIST"], "composed": []}
    assert {k.upper(): v for k, v in result.json()["tags"].items()}["TITLE"] == ["wind (live)"]


@pytest.mark.parametrize("codec", ["flac", "mp3", "aac", "alac", "opus"])
def test_gain_is_pending_and_stale_values_are_not_shown(client, library, codec):
    open_ws(client)
    dest = codec if codec in ("flac", "mp3") else "opus"
    opts = {"codec": codec} if dest == "opus" else {}
    profile = put_profile(client, **{dest: {"enabled": True, "replaygain": "track", **opts}})
    pl = plan(client, [dest], profile=profile)
    body = request_for(pl, dest)
    edit = client.patch("/api/tracks/tags", json={"track_ids": [body["track_id"]], "ops": [
        {"op": "set", "key": "REPLAYGAIN_TRACK_GAIN", "values": ["-3 dB"]},
    ]})
    assert edit.status_code == 200, edit.text
    pl = plan(client, [dest], profile=profile)
    r = client.post(URL, json={**body, "token": pl["token"]})
    assert r.status_code == 200, r.text
    assert r.json()["gain_pending"] is True
    assert "REPLAYGAIN_TRACK_GAIN" not in {k.upper() for k in r.json()["tags"]}


@pytest.mark.parametrize(("codec", "mode", "ext"), [
    ("flac", "keep", "flac"),
    ("flac_lite", "compose_keep", "flac"),
    ("mp3", "keep", "mp3"),
    pytest.param("opus", "compose_keep", "opus", marks=needs_opus),
    pytest.param("aac", "keep", "m4a", marks=needs_aac),
    pytest.param("alac", "compose_keep", "m4a", marks=needs_alac),
])
def test_separate_intl_tags_match_preview_and_file(client, settings, codec, mode, ext):
    source = hires(settings)
    audio = FLAC(source)
    originals = {"ARTIST": ["雪", "風"], "ALBUMARTIST": ["雪"], "ALBUM": ["夜"], "TITLE": ["雨"]}
    international = {"ARTIST_INTL": ["Yuki", "Wind"], "ALBUMARTIST_INTL": ["Yuki"],
                     "ALBUM_INTL": ["Night"], "TITLE_INTL": ["Rain"]}
    for key, values in {**originals, **international}.items():
        audio[key] = values
    audio.save()
    snapshot = hash_tree(settings.source)
    open_ws(client)
    assert client.put("/api/settings/general", json={"intl_format": "{international} ({original})"}).status_code == 200
    dest = "opus" if codec in ("aac", "alac", "opus") else codec
    base = settings.export_mp3 if dest in ("mp3", "opus") else settings.export_flac
    options = {"enabled": True, "base_path": str(base), "intl_titles": mode,
               "template": "{album}/{title} [{title_orig} - {title_intl}]"}
    if dest == "opus":
        options["codec"] = codec
    profile = put(client, **{dest: options})
    pl = plan(client, [dest], profile=profile)
    assert pl["ok"], pl
    body = request_for(pl, dest)
    composed = mode == "compose_keep"
    folder = "Night (夜)" if composed else "夜"
    title = "Rain (雨)" if composed else "雨"
    rel = f"{folder}/{title} [雨 - Rain].{ext}"
    assert [i["path"] for i in pl["items"]] == [rel]
    result = client.post(URL, json=body)
    assert result.status_code == 200, result.text
    preview = {k.upper(): v for k, v in result.json()["tags"].items()}
    expected_base = originals
    if composed:
        expected_base = {"ARTIST": ["Yuki (雪)", "Wind (風)"], "ALBUMARTIST": ["Yuki (雪)"],
                         "ALBUM": ["Night (夜)"], "TITLE": ["Rain (雨)"]}
    expected = {
        **expected_base, **international,
        "ARTIST": [", ".join(expected_base["ARTIST"])], "ARTISTS": expected_base["ARTIST"],
    }
    assert {k: preview[k] for k in expected} == expected
    run = run_export(client, pl)
    assert run["status"] == "done" and run["totals"]["verified"] == 1, run
    path = base / rel
    if codec in ("flac", "flac_lite"):
        actual = dict(FLAC(path))
    elif codec == "mp3":
        assert ID3(path)["TXXX:ARTIST_INTL"].text == international["ARTIST_INTL"]
        _, actual, _ = read_lossy(path)
    elif codec == "opus":
        actual = {k: v for k, v in dict(OggOpus(path)).items() if k.upper() != "METADATA_BLOCK_PICTURE"}
    else:
        assert [bytes(v) for v in MP4(path)["----:com.apple.iTunes:ARTIST_INTL"]] == [b"Yuki", b"Wind"]
        actual = _finish(atoms_to_tags(MP4(path).tags))
    assert {k.upper(): v for k, v in actual.items()} == preview
    assert hash_tree(settings.source) == snapshot


@pytest.mark.parametrize(("codec", "ext"), [
    ("flac", "flac"), ("flac_lite", "flac"), ("mp3", "mp3"),
    pytest.param("opus", "opus", marks=needs_opus),
    pytest.param("aac", "m4a", marks=needs_aac),
    pytest.param("alac", "m4a", marks=needs_alac),
])
@pytest.mark.parametrize("artist_mode", ["credit_list", "primary_list"])
def test_international_primary_and_original_tags_round_trip(client, settings, codec, ext, artist_mode):
    source = hires(settings)
    audio = FLAC(source)
    for key, values in {
        "ARTIST": ["雪", "風", "月"], "ARTIST_INTL": ["Yuki", "  ", "Moon"],
        "ALBUMARTIST": ["雪", "風"], "ALBUMARTIST_INTL": ["Yuki"],
        "ALBUM": ["夜"], "ALBUM_INTL": ["Night"], "TITLE": ["雨"],
    }.items():
        audio[key] = values
    audio.save()
    snapshot = hash_tree(settings.source)
    open_ws(client)
    dest = "opus" if codec in ("aac", "alac", "opus") else codec
    base = settings.export_mp3 if dest in ("mp3", "opus") else settings.export_flac
    options = {"enabled": True, "base_path": str(base), "intl_titles": "intl_keep", "artist_mode": artist_mode,
               "template": "{album}/{title} [{album_orig} - {album_intl}]"}
    if dest == "opus":
        options["codec"] = codec
    profile = put(client, **{dest: options})
    pl = plan(client, [dest], profile=profile)
    assert pl["ok"], pl
    rel = f"Night/雨 [夜 - Night].{ext}"
    assert [i["path"] for i in pl["items"]] == [rel]
    result = client.post(URL, json=request_for(pl, dest))
    assert result.status_code == 200, result.text
    preview = {k.upper(): v for k, v in result.json()["tags"].items()}
    expected = {
        "ARTIST": ["Yuki, 風, Moon"], "ARTISTS": ["Yuki", "風", "Moon"], "ARTIST_ORIGINAL": ["雪", "風", "月"],
        "ALBUMARTIST": ["Yuki, 風"], "ALBUMARTISTS": ["Yuki", "風"], "ALBUMARTIST_ORIGINAL": ["雪", "風"],
        "ALBUM": ["Night"], "ALBUM_ORIGINAL": ["夜"], "TITLE": ["雨"],
    }
    if artist_mode == "primary_list":
        for key in ("ARTIST", "ALBUMARTIST"):
            expected[key] = expected.pop(key + "S")
            assert key + "S" not in preview
    assert {k: preview[k] for k in expected} == expected
    assert "TITLE_ORIGINAL" not in preview
    assert not any(key.endswith("_INTL") for key in preview)
    run = run_export(client, pl)
    assert run["status"] == "done" and run["totals"]["verified"] == 1, run
    path = base / rel
    if codec in ("flac", "flac_lite"):
        actual = dict(FLAC(path))
    elif codec == "mp3":
        assert ID3(path)["TXXX:ARTIST_ORIGINAL"].text == expected["ARTIST_ORIGINAL"]
        assert ID3(path)["TPE1"].text == expected["ARTIST"]
        assert ID3(path)["TPE2"].text == expected["ALBUMARTIST"]
        if artist_mode == "credit_list":
            assert ID3(path)["TXXX:ARTISTS"].text == expected["ARTISTS"]
        _, actual, _ = read_lossy(path)
    elif codec == "opus":
        actual = {k: v for k, v in dict(OggOpus(path)).items() if k.upper() != "METADATA_BLOCK_PICTURE"}
    else:
        assert MP4(path)["©ART"] == expected["ARTIST"]
        assert MP4(path)["aART"] == expected["ALBUMARTIST"]
        if artist_mode == "credit_list":
            listed = MP4(path)["----:com.apple.iTunes:ARTISTS"]
            assert [bytes(v) for v in listed] == [v.encode() for v in expected["ARTISTS"]]
        actual = _finish(atoms_to_tags(MP4(path).tags))
    assert {k.upper(): v for k, v in actual.items()} == preview
    assert hash_tree(settings.source) == snapshot


def test_primary_list_requires_id3v24_even_after_encoder_change(client, library):
    open_ws(client)
    enc = client.get("/api/encoder-profiles").json()[0]
    enc_id = enc.pop("id")
    profile = put_profile(client, mp3={"artist_mode": "primary_list", "encoder_profile_id": enc_id})
    assert client.put(f"/api/encoder-profiles/{enc_id}", json={**enc, "id3_version": "2.3"}).is_success
    saved = client.put(f"/api/export-profiles/{profile['id']}", json=profile)
    assert saved.status_code == 400 and "ID3v2.4" in saved.text
    result = client.post("/api/export/plan", json={"profile_id": profile["id"], "destinations": ["mp3"]})
    assert result.status_code == 400 and "ID3v2.4" in result.text
    assert plan(client, ["flac"], profile=profile)["ok"]


@pytest.mark.parametrize("separator", ["", " | "])
def test_id3v23_artist_list_separator_matches_preview_and_written_frames(client, settings, separator):
    source = hires(settings)
    audio = FLAC(source)
    audio["ARTIST"] = ["Duo, Inc.", "Yuki"]
    audio["ALBUMARTISTS"] = ["Momo", "Neko"]
    audio.save()
    open_ws(client)
    [enc, *_] = client.get("/api/encoder-profiles").json()
    enc_id = enc.pop("id")
    assert client.put(f"/api/encoder-profiles/{enc_id}", json={**enc, "id3_version": "2.3"}).is_success
    profile = put_profile(client, mp3={"artist_separator": separator, "encoder_profile_id": enc_id})
    pl = plan(client, ["mp3"], profile=profile)
    preview = client.post(URL, json=request_for(pl, "mp3")).json()
    assert preview["artist_mode"] == "credit_list" and preview["artist_separator"] == separator
    assert preview["id3_version"] == "2.3"
    tags = preview["tags"]
    assert tags["ARTIST"] == ["Duo, Inc., Yuki"] and tags["ALBUMARTIST"] == ["Momo, Neko"]
    assert tags.get("ARTISTS") == (["Duo, Inc. | Yuki"] if separator else None)
    assert tags.get("ALBUMARTISTS") == (["Momo | Neko"] if separator else None)
    run = run_export(client, pl)
    assert run["totals"]["verified"] == 1, run
    path = settings.export_mp3 / pl["items"][0]["path"]
    frames = ID3(path, translate=False)
    assert frames.version[:2] == (2, 3) and frames["TPE1"].text == tags["ARTIST"]
    assert frames["TPE2"].text == tags["ALBUMARTIST"]
    if separator:
        assert frames["TXXX:ARTISTS"].text == tags["ARTISTS"]
        assert frames["TXXX:ALBUMARTISTS"].text == tags["ALBUMARTISTS"]
    else:
        assert all(key not in frames for key in ("TXXX:ARTISTS", "TXXX:ALBUMARTISTS"))


@pytest.mark.parametrize(("mode", "primary", "keep_intl", "keep_original"), [
    ("off", "風", False, False), ("keep", "風", True, False), ("off_both", "風", True, True),
    ("intl", "Wind", False, False), ("intl_keep", "Wind", False, True), ("intl_both", "Wind", True, True),
    ("compose", "Wind (風)", False, False), ("compose_keep", "Wind (風)", True, False),
    ("compose_both", "Wind (風)", True, True),
])
def test_profile_examples_follow_template_and_written_names(client, mode, primary, keep_intl, keep_original):
    assert client.put("/api/settings/general", json={"intl_format": "{international} ({original})"}).status_code == 200
    r = client.post("/api/template/intl-example", json={
        "template": "{track:02}. {title} [{title_orig} - {title_intl}]", "ext": "mp3", "intl_titles": mode,
    })
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["path"] == f"01. {primary} [風 - Wind].mp3"
    tags = result["tags"]
    assert tags["TITLE"] == [primary]
    assert tags.get("TITLE_INTL") == (["Wind"] if keep_intl else None)
    assert tags.get("TITLE_ORIGINAL") == (["風"] if keep_original else None)


def test_existing_original_values_are_preserved_or_block_the_plan(client, settings):
    source = hires(settings, tags_extra=[("TITLE_INTL", "Translated"), ("title_original", "A different value")])
    open_ws(client)
    profile = put(client, flac={"intl_titles": "compose_keep"}, mp3={"intl_titles": "intl_keep"})
    legacy = plan(client, ["flac"], profile=profile)
    assert legacy["ok"], legacy
    reply = client.post(URL, json=request_for(legacy, "flac"))
    tags = {key.upper(): values for key, values in reply.json()["tags"].items()}
    assert tags["TITLE_ORIGINAL"] == ["A different value"]
    blocked = plan(client, ["mp3"], profile=profile)
    assert not blocked["ok"]
    assert "TITLE_ORIGINAL" in blocked["items"][0]["errors"][0]
    tid = blocked["items"][0]["track_id"]
    body = {key: blocked[key] for key in ("profile_id", "destinations", "album_ids", "token")}
    reply = client.post(URL, json={**body, "track_id": tid, "destination": "mp3"})
    assert reply.status_code == 409, reply.text
    assert reply.json(raw=True)["detail"]["code"] == "intl.original_conflict"
    original = FLAC(source)["TITLE"][0]
    assert client.patch("/api/tracks/tags", json={"track_ids": [tid], "ops": [
        {"op": "set", "key": "TITLE_ORIGINAL", "values": [original]},
    ]}).status_code == 200
    allowed = plan(client, ["mp3"], profile=profile)
    assert allowed["ok"], allowed
    reply = client.post(URL, json=request_for(allowed, "mp3"))
    tags = {key.upper(): values for key, values in reply.json()["tags"].items()}
    assert tags["TITLE_ORIGINAL"] == [original]
    assert FLAC(source)["TITLE_ORIGINAL"] == ["A different value"]


def test_conflict_check_detects_changes_to_separate_intl_tags(client, settings):
    hires(settings, tags_extra=[("TITLE_INTL", "Air translated")])
    open_ws(client)
    profile = put(client, flac={"intl_titles": "keep"})
    run_export(client, plan(client, ["flac"], profile=profile))
    pl = plan(client, ["flac"], profile=profile)
    body = {k: pl[k] for k in ("profile_id", "destinations", "album_ids", "token")}
    output = settings.export_flac / pl["items"][0]["path"]
    url = "/api/export/plan/conflicts"
    assert json.loads(client.post(url, json=body).text)["state"] == "same"
    meta = FLAC(output)
    del meta["TITLE_INTL"]
    meta.save()
    assert json.loads(client.post(url, json=body).text)["state"] == "different"


@pytest.mark.parametrize(("codec", "version"), [
    ("flac", ""), ("flac_lite", ""), ("mp3", "2.3"), ("mp3", "2.4"),
    pytest.param("opus", "", marks=needs_opus),
    pytest.param("aac", "", marks=needs_aac),
    pytest.param("alac", "", marks=needs_alac),
])
def test_second_artist_never_slides_to_first_in_preview_or_file(client, settings, codec, version):
    source = hires(settings)
    audio = FLAC(source)
    audio["ARTIST"], audio["ARTIST_INTL"] = ["風"], ["Wind"]
    audio.save()
    snapshot = hash_tree(settings.source)
    open_ws(client)
    dest = "opus" if codec in ("aac", "alac", "opus") else codec
    base = settings.export_mp3 if dest in ("mp3", "opus") else settings.export_flac
    options = {"enabled": True, "base_path": str(base), "intl_titles": "keep"}
    if dest == "opus":
        options["codec"] = codec
    if version:
        encoder = client.get("/api/encoder-profiles").json()[0]
        enc_id = encoder.pop("id")
        assert client.put(f"/api/encoder-profiles/{enc_id}", json={**encoder, "id3_version": version}).is_success
        options["encoder_profile_id"] = enc_id
    profile = put(client, **{dest: options})
    tid = request_for(plan(client, [dest], profile=profile), dest)["track_id"]
    assert client.patch("/api/tracks/tags", json={"track_ids": [tid], "ops": [
        {"op": "set", "key": "ARTIST", "values": ["雪", "風"]},
    ]}).is_success
    pl = plan(client, [dest], profile=profile)
    preview = client.post(URL, json=request_for(pl, dest)).json()
    codes = preview["scrobble"]["loss_codes"]
    assert "fallback_original" in codes and ("merged_id3" in codes) == (version == "2.3")
    expected = ["雪/Wind"] if version == "2.3" else ["雪", "Wind"]
    assert {k.upper(): v for k, v in preview["tags"].items()}["ARTIST_INTL"] == expected
    run = run_export(client, pl)
    assert run["totals"]["verified"] == 1, run
    path = base / pl["items"][0]["path"]
    if codec in ("flac", "flac_lite"):
        actual = dict(FLAC(path))
    elif codec == "mp3":
        _, actual, _ = read_lossy(path)
    elif codec == "opus":
        actual = dict(OggOpus(path))
    else:
        actual = _finish(atoms_to_tags(MP4(path).tags))
    assert {k.upper(): v for k, v in actual.items()}["ARTIST_INTL"] == expected
    assert not any(k.upper().startswith("FLACFLOW_") for k in actual)
    assert hash_tree(settings.source) == snapshot
