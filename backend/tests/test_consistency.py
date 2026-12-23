import pytest
from conftest import hash_tree, wait_until
from test_export import open_ws, run_export, std_profile
from test_export_audit import make_plan
from test_structure_tags import phone, sclient, set_profile, sset  # noqa: F401

URL = "/api/folder-check"
ALL = ["paths", "required", "extra", "formats", "artists", "album", "covers", "gain"]
TAGS = [("TITLE", "Song"), ("ARTIST", "Band"), ("ALBUMARTIST", "Band"), ("ALBUM", "Record"),
        ("TRACKNUMBER", "1"), ("TRACKTOTAL", "1"), ("DISCNUMBER", "1"), ("DISCTOTAL", "1"), ("DATE", "2024")]


def compare(client, folder, profile, checks=ALL):
    opts = dict(profile_id=profile["id"], checks=checks)
    preview = client.post(URL + "/policy", json=opts).json()
    body = dict(path=str(folder), consistency_options=opts, token=preview["token"])
    before = hash_tree(folder)
    assert client.post(URL, json=body).status_code == 202
    wait_until(lambda: not client.get(URL).json()["running"])
    assert hash_tree(folder) == before
    report = client.get(URL + "/report").json()
    assert not report["error"], report
    assert report["policy"] == preview["policy"]
    return report["files"]


def test_independent_collection(client, settings, make_flac):
    root = settings.export_flac
    profile = std_profile(client)
    make_flac(root / "old.flac", TAGS + [("ARTISTS", "A"), ("ARTISTS", "B")])
    make_flac(root / "other.flac", TAGS + [("COMMENT", "personal")])
    make_flac(root / "empty.flac", [("TITLE", " "), ("DATE", "2020-03-05")])
    (root / "broken.flac").write_bytes(b"bad")
    before = client.get("/api/library/folders").json()
    rows = {r["path"]: r for r in compare(client, root, profile)}
    assert rows["broken.flac"]["status"] == "error"
    assert {"filename", "directory", "collision"} <= {i["key"] for i in rows["old.flac"]["issues"]}
    assert {"DATE", "ARTIST", "TITLE"} <= {i["key"] for i in rows["empty.flac"]["issues"]}
    assert client.get("/api/library/folders").json() == before
    assert "old.flac" in client.get(URL + "/report?csv=true").text
    assert client.post(URL, json=dict(path=str(root), consistency_options=dict(profile_id=profile["id"], checks=ALL), token="old")).status_code == 409


def test_current_export(client, settings, make_flac):
    make_flac(settings.source / "Acquisti" / "Album" / "song.flac", TAGS)
    open_ws(client)
    profile = std_profile(client)
    plan, _ = make_plan(client, profile, ["flac", "mp3"])
    assert run_export(client, plan)["totals"]["error"] == 0
    for root in (settings.export_flac, settings.export_mp3):
        rows = compare(client, root, profile, ["paths", "artists", "formats"])
        assert len(rows) == 1 and rows[0]["status"] == "ok", rows


@pytest.mark.parametrize("codec", ["opus", "aac", "alac"])
def test_phone_export(codec, sclient, sset, make_flac):  # noqa: F811
    from flacflow.core.export.lossy_encoder import encoder_missing
    if encoder_missing(codec):
        pytest.skip(codec)
    make_flac(sset.source / "Acquisti" / "Album" / "song.flac", TAGS)
    profile = set_profile(sclient, sset, opus={"codec": codec})
    open_ws(sclient)
    plan, _ = make_plan(sclient, profile, ["opus"])
    assert run_export(sclient, plan)["totals"]["error"] == 0
    rows = compare(sclient, phone(sset), profile, ["paths", "artists", "formats"])
    assert rows[0]["format"] == codec
    assert rows[0]["status"] == "ok", rows


def test_artist_evidence_and_selected_rules(client, settings, make_flac):
    root = settings.export_flac
    profile = std_profile(client)
    make_flac(root / "duet.flac", TAGS + [("ARTISTS", "A"), ("ARTISTS", "B")])
    make_flac(root / "name.flac", [("ARTIST", "AC/DC")])
    profile["flac"]["artist_mode"] = "primary_list"
    assert client.put(f"/api/export-profiles/{profile['id']}", json=profile).is_success
    duet, single = compare(client, root, profile, ["artists"])
    assert duet["credits"]["ARTISTS"] == ["A", "B"]
    assert duet["issues"][0]["expected"] == ["A", "B"]
    assert single["status"] == "unknown"
    assert single["credits"] == {"ARTIST": ["AC/DC"]}
    profile["flac"]["artist_mode"] = "credit_only"
    assert client.put(f"/api/export-profiles/{profile['id']}", json=profile).is_success
    duet, single = compare(client, root, profile, ["artists"])
    assert single["status"] == "ok"
    assert duet["issues"][0]["key"] == "ARTISTS"
    assert duet["issues"][0]["expected"] == []


def test_only_requested_checks_and_snapshot(client, settings, make_flac):
    from sqlmodel import Session

    from flacflow.db.models import Rule
    root = settings.export_flac
    profile = std_profile(client)
    make_flac(root / "one.flac", TAGS + [("PRIVATE", "mine"), ("GENRE", "Hip Hop")])
    with Session(client.app.state.engine) as session:
        session.add(Rule(type="tag_blacklist", pipeline="common", params={"tags": ["PRIVATE"]}))
        session.add(Rule(type="canonicalize_genres", pipeline="common", params={"aliases": ["Hip Hop = Hip-Hop"]}))
        session.commit()
    row, = compare(client, root, profile, ["extra", "formats"])
    assert any(i["key"] == "PRIVATE" and i["expected"] == "tag_blacklist" and i["rule"] for i in row["issues"])
    assert any(i["key"] == "GENRE" and i["expected"] == ["Hip-Hop"] for i in row["issues"])
    assert all(i["group"] in ("formats", "extra") for i in row["issues"])
    row, = compare(client, root, profile, ["album"])
    assert row["skipped"] == ["album"] and row["status"] == "partial"


def test_cancel_and_changed_file(client, settings, make_flac, monkeypatch):
    import threading

    from flacflow.core import consistency
    root = settings.export_flac
    profile = std_profile(client)
    make_flac(root / "one.flac", TAGS)
    identities = iter([(1,), (2,)])
    monkeypatch.setattr(consistency, "_identity", lambda path: next(identities))
    row, = compare(client, root, profile)
    assert row["status"] == "unknown" and row["issues"][0]["key"] == "changed"
    started = threading.Event()

    def hold(root, files, policy, cancel, progress):
        started.set()
        cancel.wait(5)
        return [{"status": "ok"}]

    monkeypatch.setattr(consistency, "scan", hold)
    opts = dict(profile_id=profile["id"], checks=ALL)
    preview = client.post(URL + "/policy", json=opts).json()
    body = dict(path=str(root), consistency_options=opts, token=preview["token"])
    assert client.post(URL, json=body).status_code == 202
    assert started.wait(5)
    assert client.post(URL + "/cancel").json()["cancelling"]
    wait_until(lambda: not client.get(URL).json()["running"])
    report = client.get(URL + "/report").json()
    assert report["cancelled"] and report["files"] == []


def test_snapshot_rejects_live_changes_and_unapproved_folders(client, settings, make_flac):
    profile = std_profile(client)
    root = settings.export_flac
    make_flac(root / "test.flac", TAGS)
    opts = dict(profile_id=profile["id"], checks=["paths"])
    snapshot = client.post(URL + "/policy", json=opts).json()
    body = dict(path=str(settings.source), consistency_options=opts, token=snapshot["token"])
    assert client.post(URL, json=body).status_code == 400
    profile["flac"]["template"] = "{title}"
    assert client.put(f"/api/export-profiles/{profile['id']}", json=profile).is_success
    assert client.post(URL, json={**body, "path": str(root)}).status_code == 409
    row, = compare(client, root, profile, ["paths"])
    assert row["issues"][0]["expected"] == "Song.flac"


def test_no_external_notifications_or_integrity_decode(client, settings, make_flac, monkeypatch):
    from flacflow.core import folder_check
    calls = []
    monkeypatch.setattr(folder_check, "decode_check", lambda *args: calls.append("decode"))
    monkeypatch.setattr(client.app.state.folder_check, "on_event", lambda *args: calls.append("event"))
    make_flac(settings.export_flac / "missing.flac", [("TITLE", "Only title")])
    before = client.get("/api/workspace").json()
    row, = compare(client, settings.export_flac, std_profile(client), ["required"])
    assert row["status"] == "different"
    assert client.get("/api/workspace").json() == before
    assert calls == []


def test_id3_multiple_values_and_stale_frames(client, settings, make_flac):
    from mutagen.id3 import ID3, TPE1, TXXX
    make_flac(settings.source / "Acquisti" / "Album" / "song.flac", TAGS)
    open_ws(client)
    profile = std_profile(client)
    profile["mp3"]["artist_mode"] = "primary_list"
    assert client.put(f"/api/export-profiles/{profile['id']}", json=profile).is_success
    plan, _ = make_plan(client, profile, ["mp3"])
    assert run_export(client, plan)["totals"]["error"] == 0
    mp3 = next(settings.export_mp3.rglob("*.mp3"))
    frames = ID3(mp3)
    frames.add(TPE1(encoding=3, text=["A", "B"]))
    frames.add(TXXX(encoding=3, desc="ARTISTSORT", text=["Band"]))
    frames.save(mp3, v2_version=4)
    row, = compare(client, settings.export_mp3, profile, ["artists", "extra"])
    assert row["credits"]["TPE1"] == ["A", "B"]
    assert any(i["actual"] == "TXXX:ARTISTSORT" and i["expected"] == "TSOP" for i in row["issues"])
    frames.add(TPE1(encoding=3, text=["A; B"]))
    frames.save(mp3, v2_version=4)
    row, = compare(client, settings.export_mp3, profile, ["artists"])
    assert row["credits"]["TPE1"] == ["A; B"]
    assert row["status"] == "unknown"
