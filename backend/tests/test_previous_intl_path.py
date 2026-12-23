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
    assert "New international title" in warning["files"][0]["new"]
    Path(warning["files"][0]["old"]).unlink()
    assert not previous(renamed)


def test_renamed_album_retry_matches_full_export(client, settings, make_flac, monkeypatch):
    import errno

    from test_export import hash_tree, runner, wait_run

    fields = {"TOTALTRACKS": "29", "TOTALDISCS": "1", "YEAR": "2022", "COMMENT": "OTOTOY"}
    for i in range(1, 30):
        make_flac(settings.source / f"Acquisti/OTOTOY/Suzume/{i:02}.flac", [
            ("ARTIST", "RADWIMPS"), ("ALBUMARTIST", "RADWIMPS"), ("ALBUM", "すずめの戸締まり"),
            ("TITLE", f"Track {i}"), ("TRACKNUMBER", str(i)), ("DATE", "2022"), *fields.items(),
        ])
    before = hash_tree(settings.source)
    open_ws(client)
    ids = sorted({item["track_id"] for item in plan(client)["items"]})

    def rename(title):
        ops = [{"op": "set", "key": "ALBUM_INTL", "values": [title]}]
        ops.extend({"op": "remove", "key": key} for key in fields)
        assert client.patch("/api/tracks/tags", json={"track_ids": ids, "ops": ops}).is_success

    def cleanup(run):
        return client.get(f"/api/export/runs/{run['id']}/cleanup").json(raw=True)

    rename("Suzume")
    first = run_export(client, plan(client))
    assert first["totals"]["verified"] == 58
    assert cleanup(first)["delete_allowed"]
    rename("Suzume (Motion Picture Soundtrack)")
    preview = plan(client, raw=True)
    groups = [w["params"] for w in preview["warnings"] if w["code"] == "plan.previous_intl_path"]
    assert sorted(g["destination"] for g in groups) == ["FLAC", "MP3"]
    for group in groups:
        assert group["n"] == len(group["files"]) == 29
        assert "Motion Picture Soundtrack" in group["new"]
        assert all(Path(pair["old"]).is_file() and not Path(pair["new"]).exists() for pair in group["files"])

    export_track = runner.ExportManager._export_track
    errors = []

    def fail_three(self, job, cfg):
        if job.destination == "mp3" and len(errors) < 3:
            errors.append(job.path)
            raise OSError(errno.EINVAL, "Invalid argument")
        return export_track(self, job, cfg)

    monkeypatch.setattr(runner.ExportManager, "_export_track", fail_three)
    run = run_export(client, preview)
    assert run["totals"]["error"] == 3
    retry = client.post(f"/api/export/runs/{run['id']}/retry")
    final = wait_run(client, retry.json()["id"])
    assert final["totals"]["verified"] == 3 and final["totals"]["skipped"] == 55
    assert cleanup(final)["delete_allowed"]
    mp3 = next(g for g in groups if g["destination"] == "MP3")
    reused = next(Path(pair["new"]) for pair in mp3["files"] if not pair["new"].endswith(tuple(errors)))
    reused.write_bytes(b"changed")
    assert not cleanup(final)["delete_allowed"]
    assert hash_tree(settings.source) == before
