from __future__ import annotations

import shutil

import pytest
from mutagen.flac import FLAC
from sqlmodel import Session
from test_export import account_for_versions, open_ws, run_export, std_profile, wait_run

from flacflow.db.models import ExportRun


def test_album_suffixes_separate_editions_and_follow_run_and_recovery(client, library, settings):
    shutil.copytree(library / "OTOTOY" / "Night", library / "Qobuz" / "Night")
    open_ws(client)
    account_for_versions(client)
    albums = [a for a in client.get("/api/albums").json() if a["name"] == "Night"]
    oto = next(a for a in albums if "/OTOTOY/" in a["folder_rel"])
    qobuz = next(a for a in albums if "/Qobuz/" in a["folder_rel"])
    providers = client.get("/api/providers").json()["providers"]
    provider_id = next(p["id"] for p in providers if p["name"] == "OTOTOY")
    assigned = client.post("/api/albums/assign-provider", json={"album_ids": [oto["id"]], "provider_id": provider_id})
    assert assigned.status_code == 200, assigned.text
    profile = std_profile(client)
    response = client.put(
        f"/api/export-profiles/{profile['id']}",
        json={**profile, "flac": {**profile["flac"], "cover_jpg": True, "manifest": True, "playlist": True}},
    )
    assert response.status_code == 200, response.text
    request = {
        "profile_id": profile["id"],
        "destinations": ["flac", "mp3"],
        "album_ids": [oto["id"], qobuz["id"]],
    }
    default = client.post("/api/export/plan", json=request).json()
    assert not default["ok"]

    matching = client.post("/api/export/plan", json={
        **request, "album_folder_suffixes": {str(oto["id"]): "[Edition]", str(qobuz["id"]): "[EDITION]"},
    }).json(raw=True)
    assert not matching["ok"]
    assert any(e["code"] == "plan.shared_album_folder" for e in matching["errors"])

    suffixes = {str(oto["id"]): "[{provider}]", str(qobuz["id"]): "[{bitdepth} bit {samplerate} Hz]"}
    response = client.post("/api/export/plan", json={**request, "album_folder_suffixes": suffixes})
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["ok"], [*preview["errors"], *(i["errors"] for i in preview["items"] if i["errors"])]
    folders = {str(oto["id"]): "Yuki/Night [OTOTOY]", str(qobuz["id"]): "Yuki/Night [16 bit 44100 Hz]"}
    for id_, folder in folders.items():
        assert preview["edition_folders"][id_] == {
            "flac": [str(settings.export_flac / folder)],
            "mp3": [str(settings.export_mp3 / folder)],
        }
    for item in preview["items"]:
        assert item["path"].startswith(f"{folders[str(item['album_id'])]}/Disc ")
    for key in ("covers", "manifests", "playlists"):
        assert len(preview[key]) == 2
        for accessory in preview[key]:
            assert accessory["path"].startswith(f"{folders[str(accessory['album_id'])]}/")

    stale_request = {**request, "token": preview["token"], "album_folder_suffixes": {str(oto["id"]): "[New]"}}
    assert client.post("/api/export/runs", json=stale_request).status_code == 409
    completed = run_export(client, preview, album_folder_suffixes=suffixes)
    assert completed["status"] == "done"
    first = next(i for i in preview["items"] if i["destination"] == "flac")
    output = settings.export_flac / first["path"]
    assert FLAC(output)["ALBUM"] == ["Night"]
    assert client.get("/api/export-profiles").json()[0]["flac"]["template"] == profile["flac"]["template"]

    current = client.post("/api/export/plan", json={**request, "album_folder_suffixes": suffixes}).json()
    compared = client.post("/api/export/plan/conflicts", json={
        **request, "album_folder_suffixes": suffixes, "token": current["token"],
    })
    assert compared.status_code == 200, compared.text
    assert first["path"] in compared.text

    with Session(client.app.state.engine) as session:
        run = session.get(ExportRun, completed["id"])
        run.status = "interrupted"
        session.add(run)
        session.commit()
    output.unlink()
    response = client.post(f"/api/export/runs/{completed['id']}/recovery")
    assert response.status_code == 200, response.text
    review = response.json()
    assert review["missing"] == {"flac": 1}
    assert review["request"]["album_folder_suffixes"] == suffixes
    resumed = client.post("/api/export/runs", json=review["request"])
    assert resumed.status_code == 202, resumed.text
    assert wait_run(client, resumed.json()["id"])["totals"]["verified"] == 1
    assert output.is_file()


@pytest.mark.parametrize(("suffix", "code"), [
    ("../nested", "plan.edition_segment"),
    ("[{unknown}]", "plan.edition_missing"),
    ("[{title}]", "plan.edition_inconsistent"),
    ("{title|replace:missing_arg}", "plan.edition_template"),
    ("x" * 255, "plan.edition_too_long"),
])
def test_album_suffix_rejects_invalid_or_inconsistent_labels(client, library, suffix, code):
    open_ws(client)
    album = next(a for a in client.get("/api/albums").json() if a["name"] == "Night")
    response = client.post("/api/export/plan", json={
        "profile_id": std_profile(client)["id"],
        "destinations": ["flac"],
        "album_ids": [album["id"]],
        "album_folder_suffixes": {str(album["id"]): suffix},
    })
    assert response.status_code == 200, response.text
    preview = response.json(raw=True)
    assert not preview["ok"]
    assert code in {e["code"] for item in preview["items"] for e in item["errors"]}


def test_suffix_creates_album_folder_for_flat_profile(client, library, settings):
    open_ws(client)
    album = next(a for a in client.get("/api/albums").json() if a["name"] == "Blue")
    profile = std_profile(client)
    created = client.post("/api/export-profiles", json={
        **profile, "name": "Flat tracks", "flac": {**profile["flac"], "template": "{track:02}. {title}"},
    })
    assert created.status_code == 201, created.text
    response = client.post("/api/export/plan", json={
        "profile_id": created.json()["id"], "destinations": ["flac"], "album_ids": [album["id"]],
        "album_folder_suffixes": {str(album["id"]): "[Archive]"},
    })
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["ok"], preview
    assert preview["items"][0]["path"] == "Blue [Archive]/01. E=mc2.flac"
    assert preview["edition_folders"][str(album["id"])] == {"flac": [str(settings.export_flac / "Blue [Archive]")]}


def test_profile_edition_folders_and_keep_both(client, library, settings):
    from sqlmodel import select

    from flacflow.db.models import Album, Track

    open_ws(client)
    aid = next(a["id"] for a in client.get("/api/albums").json() if a["name"] == "Night")
    profile = std_profile(client)
    request = {"profile_id": profile["id"], "destinations": ["flac", "mp3"], "album_ids": [aid]}
    response = client.put(f"/api/export-profiles/{profile['id']}", json={
        **profile, "flac": {**profile["flac"], "edition_folders": "compact"},
    })
    assert response.status_code == 200
    with Session(client.app.state.engine) as session:
        for track in session.exec(select(Track).where(Track.album_id == aid)):
            track.current_tags = {**track.current_tags, "EDITION": ["Expanded Edition"]}
            session.add(track)
        session.commit()
    preview = client.post("/api/export/plan", json=request).json()
    assert preview["ok"], preview
    assert preview["edition_folders"][str(aid)] == {
        "flac": [str(settings.export_flac / "Yuki/Night [Expanded Edition] [16bit-44.1kHz]")],
    }
    with Session(client.app.state.engine) as session:
        album = session.get(Album, aid)
        album.purchase_choice = {"action": "both", "suffix": "[Other]"}
        session.add(album)
        session.commit()
    folder = settings.export_flac / "Yuki/Night [Other]"
    folder.mkdir(parents=True)
    (folder / "old.flac").touch()
    preview = client.post("/api/export/plan", json=request).json(raw=True)
    assert not preview["ok"]
    assert any(e["code"] == "plan.edition_occupied" for e in preview["errors"])


def test_publication_labels_are_optional_exact_and_destination_specific(client, library):
    from sqlmodel import select

    from flacflow.db.models import Track

    open_ws(client)
    aid = next(a["id"] for a in client.get("/api/albums").json() if a["name"] == "Night")
    profile = std_profile(client)
    req = {"profile_id": profile["id"], "destinations": ["flac", "mp3"], "album_ids": [aid]}
    response = client.put(f"/api/export-profiles/{profile['id']}", json={
        **profile, "flac": {**profile["flac"], "edition_folders": "compact", "edition_country": True,
                            "edition_catalog": True, "edition_mastering": True, "edition_omit_standard": True},
        "mp3": {**profile["mp3"], "edition_folders": "compact"},
    })
    assert response.is_success
    with Session(client.app.state.engine) as session:
        for track in session.exec(select(Track).where(Track.album_id == aid)):
            track.current_tags = {**track.current_tags, "ALBUM": ["Music [CAT-10]"], "EDITION": ["Standard Edition"],
                                  "RELEASECOUNTRY": ["US"], "CATNO": ["CAT-1"], "MASTERING": ["2024 Remaster"]}
            session.add(track)
        session.commit()
    preview = client.post("/api/export/plan", json=req).json()
    assert preview["ok"], preview
    paths = preview["edition_folders"][str(aid)]
    assert paths["flac"][0].endswith("Music [CAT-10] [2024 Remaster] [CAT-1] [US] [16bit-44.1kHz]")
    assert paths["mp3"][0].endswith("Music [CAT-10] [Standard Edition] [16bit-44.1kHz]")
    with Session(client.app.state.engine) as session:
        track = session.exec(select(Track).where(Track.album_id == aid)).first()
        track.current_tags = {**track.current_tags, "RELEASECOUNTRY": ["JP"]}
        session.add(track)
        session.commit()
    assert not client.post("/api/export/plan", json=req).json()["ok"]
    manual = client.post("/api/export/plan", json={**req, "album_folder_suffixes": {str(aid): "[Standard Edition]"}}).json()
    assert manual["ok"] and manual["edition_folders"][str(aid)]["flac"][0].endswith("Music [CAT-10] [Standard Edition]")


def test_mastering_requires_explicit_evidence():
    from flacflow.core.mastering import common

    assert common([{"DATE": ["2024"], "ALBUM": ["Spectrum"]}]) == ""
    assert common([{"EDITION": ["Deluxe Edition 2024 Remaster"]}]) == "2024 Remaster"
    assert common([{"MASTERING": ["Original"]}, {}]) is None
    assert common([{"ALBUM": ["Spectrum (2024 Remaster)"]}]) == "2024 Remaster"


def test_automatic_suffix_rejects_multiple_editions_on_one_track():
    from flacflow.core.export.planner import DestinationConfig, _source_labels, tpl
    from flacflow.db.models import Track

    track = Track(current_tags={"EDITION": ["Standard Edition", "Expanded Edition"]},
                  bit_depth=16, sample_rate=44100, lossy=False)
    labels, error = _source_labels([track], "", DestinationConfig(edition_folders="compact"), tpl.SanitizeConfig())
    assert not labels and error is not None


def test_complete_works_export_has_one_label_before_or_after_split(client, library):
    open_ws(client)
    aid = next(a["id"] for a in client.get("/api/albums").json() if a["name"] == "Night")
    profile = std_profile(client)
    assert client.put(f"/api/export-profiles/{profile['id']}", json={
        **profile, "flac": {**profile["flac"], "edition_folders": "compact"},
    }).is_success
    ids = [t["id"] for t in client.get(f"/api/albums/{aid}/tracks").json()["tracks"]]
    for title, edition in (("LUX (Complete Works)", None), ("LUX", "Complete Works")):
        ops = [{"op": "set", "key": "ALBUM", "values": [title]}]
        if edition:
            ops.append({"op": "set", "key": "EDITION", "values": [edition]})
        assert client.patch("/api/tracks/tags", json={"track_ids": ids, "ops": ops}).is_success
        preview = client.post("/api/export/plan", json={
            "profile_id": profile["id"], "destinations": ["flac"], "album_ids": [aid],
        }).json()
        assert preview["ok"], preview
        folder = preview["edition_folders"][str(aid)]["flac"][0]
        assert folder.count("Complete Works") == 1
        if edition:
            assert "LUX [Complete Works]" in folder
