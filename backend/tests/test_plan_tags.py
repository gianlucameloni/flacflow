import pytest
from conftest import hash_tree
from mutagen.flac import FLAC
from test_audition import request_for
from test_export import open_ws, plan, run_export
from test_export_opus_aac_playlists import hist_rows, put_profile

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
