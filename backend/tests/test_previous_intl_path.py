from pathlib import Path

from test_export import open_ws, plan, run_export
from test_export_opus_aac_playlists import put_profile


def test_changed_language_warns_only_while_previous_file_is_present(client, library):
    open_ws(client)
    profile = put_profile(client, flac={"intl_titles": "off"})
    pl = plan(client, ("flac",), profile=profile)
    tid = pl["items"][0]["track_id"]
    assert client.patch("/api/tracks/tags", json={"track_ids": [tid], "ops": [
        {"op": "set", "key": "TITLE_INTL", "values": ["New international title"]},
    ]}).status_code == 200
    assert run_export(client, plan(client, ("flac",), profile=profile))["status"] == "done"

    def previous(p):
        return [w["params"] for w in plan(client, ("flac",), profile=p, raw=True)["warnings"]
                if w["code"] == "plan.previous_intl_path"]

    assert not previous(profile)
    renamed = put_profile(client, flac={"intl_titles": "compose"})
    warning, = previous(renamed)
    assert "New international title" in warning["new"]
    Path(warning["old"]).unlink()
    assert not previous(renamed)
