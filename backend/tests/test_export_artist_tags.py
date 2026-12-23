import pytest
from test_export_opus_aac_playlists import put_profile

from flacflow.core import artist_credits, overlay, tag_schema
from flacflow.core.export.artist_tags import destination_tags
from flacflow.core.export.profiles import FlacConfig, Mp3Config
from flacflow.core.intl_compose import DEFAULT_FORMAT, source_names


@pytest.mark.parametrize(("intl_mode", "credit", "names"), [
    ("off_both", "Duo, Inc. & 雪 feat. 風", ["Duo, Inc.", "雪", "風"]),
    ("intl_both", "Duo, Inc. & Yuki feat. 風", ["Duo, Inc.", "Yuki", "風"]),
    ("compose_both", "Duo, Inc. & 雪 (Yuki) feat. 風", ["Duo, Inc.", "雪 (Yuki)", "風"]),
])
def test_confirmed_boundaries_preserve_the_credit_and_project_names(intl_mode, credit, names):
    original = "Duo, Inc. & 雪 feat. 風"
    layout = artist_credits.Credit(original, [3, 5], ["", "Yuki", ""])
    result = destination_tags({
        "ARTIST": [original], "ARTIST_INTL": [layout.alternate],
        artist_credits.layout_key("ARTIST"): [layout.serialized()],
    }, FlacConfig(intl_titles=intl_mode), DEFAULT_FORMAT)
    assert result["ARTIST"] == [credit] and result["ARTISTS"] == names
    assert result["ARTISTS_INTL"] == ["Duo, Inc.", "Yuki", "風"]
    assert result["ARTIST_ORIGINAL"] == [original] and result["ARTIST_INTL"] == [layout.alternate]


def test_punctuation_and_whole_translation_cannot_supply_artist_names():
    original = "雪 & 風"
    tags = {"ARTIST": [original], "ARTIST_INTL": ["One Duo"]}
    cfg = FlacConfig(intl_titles="intl")
    assert destination_tags(tags, cfg, DEFAULT_FORMAT) == {"ARTIST": ["One Duo"]}

    # Confirming the original split does not automatically split up a separately stored whole-credit translation.
    layout = artist_credits.Credit(original, [1], ["", ""])
    tags[artist_credits.layout_key("ARTIST")] = [layout.serialized()]
    assert destination_tags(tags, cfg, DEFAULT_FORMAT) == {"ARTIST": ["One Duo"], "ARTISTS": ["雪", "風"]}

    tags.pop("ARTIST_INTL")
    assert destination_tags(tags, cfg, DEFAULT_FORMAT) == {"ARTIST": [original], "ARTISTS": ["雪", "風"]}


def test_existing_split_feat_artist_lists_keep_their_membership_order_and_known_names():
    tags = {"ARTIST": ["雪"], "ARTIST_INTL": ["Yuki"], "ARTISTS": ["雪", "Duo, Inc."]}
    assert "ARTISTS" in tag_schema.whitelist_tags(tag_schema.default_schema())
    assert "ALBUMARTISTS" in tag_schema.whitelist_tags(tag_schema.default_schema())
    assert destination_tags(tags, FlacConfig(intl_titles="intl"), DEFAULT_FORMAT) == {
        "ARTIST": ["Yuki"], "ARTISTS": ["Yuki", "Duo, Inc."],
    }
    assert destination_tags(tags, FlacConfig(artist_mode="keep", intl_titles="off"), DEFAULT_FORMAT) == {
        "ARTIST": ["雪"], "ARTISTS": ["雪", "Duo, Inc."],
    }


@pytest.mark.parametrize("cfg", [FlacConfig(artist_mode="credit_only"), Mp3Config()])
def test_artist_credit_remains_when_only_a_list_was_present_and_no_list_is_written(cfg):
    tags = {"ARTISTS": ["Duo, Inc.", "雪"], "ALBUMARTISTS": ["Hana", "Yuki"]}
    result = destination_tags(tags, cfg, DEFAULT_FORMAT, "2.3")
    assert result == {"ARTIST": ["Duo, Inc., 雪"], "ALBUMARTIST": ["Hana, Yuki"]}


def test_source_name_recovery_uses_the_exported_plural_as_evidence():
    tags = {"ARTIST": ["雪", "風"], "ARTIST_INTL": ["Yuki", "Wind"]}
    fmt = DEFAULT_FORMAT
    written = destination_tags(tags, FlacConfig(intl_titles="intl_keep"), fmt)
    assert written == {"ARTIST": ["Yuki, Wind"], "ARTISTS": ["Yuki", "Wind"], "ARTIST_ORIGINAL": ["雪", "風"]}
    recovered = source_names(written, "intl_keep", fmt)
    assert recovered["ARTIST"] == recovered["ARTISTS"] == tags["ARTIST"]
    assert recovered["ARTIST_INTL"] == tags["ARTIST_INTL"]


def test_primary_list_round_trip_recovers_individual_original_names():
    tags = {"ARTIST": ["雪", "風"], "ARTIST_INTL": ["Yuki", "Wind"]}
    cfg = FlacConfig(artist_mode="primary_list", intl_titles="intl_keep")
    written = destination_tags(tags, cfg, DEFAULT_FORMAT)
    assert written == {"ARTIST": ["Yuki", "Wind"], "ARTIST_ORIGINAL": ["雪", "風"]}
    recovered = source_names(written, "intl_keep", DEFAULT_FORMAT)
    assert recovered["ARTIST"] == tags["ARTIST"]
    assert recovered["ARTIST_INTL"] == tags["ARTIST_INTL"]


def test_primary_list_uses_confirmed_names_and_preserves_unsplit_credits():
    cfg = FlacConfig(artist_mode="primary_list", intl_titles="intl")
    credit = artist_credits.Credit("雪 feat. 風", [1], ["Yuki", "Wind"])
    tags = {"ARTIST": [credit.original], "ARTIST_INTL": [credit.alternate],
            artist_credits.layout_key("ARTIST"): [credit.serialized()],
            "ALBUMARTIST": ["Earth, Wind & Fire"]}
    assert destination_tags(tags, cfg, DEFAULT_FORMAT) == {
        "ARTIST": ["Yuki", "Wind"], "ALBUMARTIST": ["Earth, Wind & Fire"],
    }
    tags.update(ARTISTS=["風", "雪"], ALBUMARTISTS=["Jay-Z", "Kanye West"])
    assert destination_tags(tags, cfg, DEFAULT_FORMAT) == {
        "ARTIST": ["Wind", "Yuki"], "ALBUMARTIST": ["Jay-Z", "Kanye West"],
    }


def test_artist_settings_round_trip_and_separator_validation(client):
    profile = put_profile(client, flac={"artist_mode": "keep"}, mp3={"artist_mode": "credit_only", "artist_separator": " | "})
    document = client.get("/api/settings/file").json()
    put_profile(client, flac={"artist_mode": "credit_list"}, mp3={"artist_separator": ""})
    imported = client.post("/api/settings/file/import", json={"document": document, "mode": "merge"})
    assert imported.is_success, imported.text
    restored = client.get("/api/export-profiles").json()[0]
    assert restored["flac"]["artist_mode"] == "keep"
    assert restored["mp3"]["artist_mode"] == "credit_only" and restored["mp3"]["artist_separator"] == " | "
    for bad in ("x" * 33, "\n", "\x00"):
        bad_profile = {**profile, "mp3": {**profile["mp3"], "artist_separator": bad}}
        assert not client.put(f"/api/export-profiles/{profile['id']}", json=bad_profile).is_success


def test_workspace_hints_follow_destination_projection():
    from flacflow.core.export.tag_preview import tag_effects

    tags = {"ARTISTS": ["Alice", "Bob"], "ARTIST": ["Alice & Bob"], "TITLE": ["風"], "TITLE_INTL": ["Wind"],
            "GENRE": ["Pop"], "REPLAYGAIN_TRACK_GAIN": ["-3 dB"]}
    cfg = FlacConfig(artist_mode="primary_list", intl_titles="compose", replaygain="track")
    out = destination_tags(tags, cfg, DEFAULT_FORMAT)
    del out["REPLAYGAIN_TRACK_GAIN"]
    assert tag_effects(tags, out, cfg, DEFAULT_FORMAT, True) == {
        "ARTIST": "changed", "ARTISTS": "ARTIST", "TITLE_INTL": "TITLE", "TITLE": "changed",
        "REPLAYGAIN_TRACK_GAIN": "pending",
    }
    cfg = FlacConfig(artist_mode="credit_only", intl_titles="off")
    assert tag_effects(tags, destination_tags(tags, cfg, DEFAULT_FORMAT), cfg, DEFAULT_FORMAT, False) == {
        "ARTISTS": "excluded", "TITLE_INTL": "excluded",
    }


def test_grid_hints_follow_enabled_destinations_and_never_return_track_values(client, library):
    from test_export import open_ws

    open_ws(client)
    put_profile(client, flac={"enabled": True, "artist_mode": "primary_list"},
                mp3={"enabled": True, "artist_mode": "credit_list"}, opus={"enabled": False})
    tracks = client.get("/api/tracks").json()["tracks"]
    tid = tracks[0]["id"]
    result = client.patch("/api/tracks/tags", json={"track_ids": [tid], "ops": [
        {"op": "set", "key": "ARTISTS", "values": ["One", "Two"]},
        {"op": "set", "key": "LYRICS", "values": ["Do not send me back"]},
    ]})
    assert result.status_code == 200
    url = "/api/tracks/export-hints"
    response = client.post(url, json={"track_ids": [tid, tid, -1]})
    assert response.status_code == 200
    assert "Do not send me back" not in response.text
    outputs = {d["format"]: d["outputs"] for d in response.json()["destinations"]}
    assert set(outputs) == {"flac", "mp3"}
    [flac] = outputs["flac"]
    assert flac["track_ids"] == [tid] and "tags" not in flac
    assert flac["effects"]["ARTISTS"] == "ARTIST"
    assert "ARTISTS" not in outputs["mp3"][0]["effects"]
    assert client.post(url, json={"track_ids": [tid] * 129}).status_code == 422


def test_reconfirm_legacy_album_credit_then_reorder_and_clear():
    layout = artist_credits.manual(["RADWIMPS", " & ", "陣内一真"], ["", "Kazuma Jinnouchi"])
    key = artist_credits.layout_key("ALBUMARTIST")
    original = {"ALBUMARTIST": [layout.original], "ALBUMARTIST_INTL": [layout.alternate],
                "ALBUMARTISTS": ["RADWIMPS", "陣内一真"], key: [layout.serialized()]}
    assert overlay.apply_ops(original, []) == original
    tags = overlay.apply_ops(original, [overlay.TagOp("set", key, original[key])])
    assert tags["ALBUMARTISTS_INTL"] == ["RADWIMPS", "Kazuma Jinnouchi"]
    tags = overlay.apply_ops(tags, [overlay.TagOp("set", "ALBUMARTISTS", ["陣内一真", "RADWIMPS", "Other"])])
    assert tags["ALBUMARTISTS_INTL"] == ["Kazuma Jinnouchi", "RADWIMPS", "Other"]
    assert "ALBUMARTISTS_INTL" not in overlay.apply_ops(tags, [overlay.TagOp("remove", "ALBUMARTIST_INTL")])
    assert "ALBUMARTISTS_INTL" not in overlay.apply_ops(tags, [overlay.TagOp("remove", "ALBUMARTISTS")])


def test_list_variants_respect_both_destination_choices():
    tags = {"ARTIST": ["雪 & 風"], "ARTISTS": ["雪", "風"], "artists_intl": ["Yuki", "Wind"]}
    assert "ARTISTS_INTL" in tag_schema.whitelist_tags(tag_schema.default_schema())
    for mode in ("credit_only", "primary_list"):
        cfg = FlacConfig(artist_mode=mode, intl_titles="keep")
        assert "artists_intl" not in destination_tags(tags, cfg, DEFAULT_FORMAT)
    for mode in ("off", "intl", "compose", "intl_keep"):
        out = destination_tags(tags, FlacConfig(intl_titles=mode), DEFAULT_FORMAT)
        assert "artists_intl" not in out
        if mode == "intl":
            assert out["ARTISTS"] == ["Yuki", "Wind"]
    assert destination_tags(tags, FlacConfig(intl_titles="keep"), DEFAULT_FORMAT) == tags
    assert "artists_intl" not in destination_tags(tags, Mp3Config(intl_titles="keep"), DEFAULT_FORMAT, "2.3")
    assert overlay.apply_ops(tags, [overlay.TagOp("set", "ARTISTS", ["風", "雪"])])["artists_intl"] == ["Wind", "Yuki"]
