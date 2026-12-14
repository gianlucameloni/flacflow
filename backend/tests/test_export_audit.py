from __future__ import annotations

import json
from pathlib import Path

from conftest import hash_tree, jpeg_bytes
from mutagen.flac import FLAC
from mutagen.id3 import ID3, TIT2
from test_export import open_ws, run_export, std_profile


def make_plan(client, profile, destinations):
    request = {"profile_id": profile["id"], "destinations": destinations}
    response = client.post("/api/export/plan", json=request)
    assert response.status_code == 200 and response.json()["ok"], response.text
    plan = response.json()
    return plan, {**request, "token": plan["token"]}


def audit(client, request):
    response = client.post("/api/export/plan/audit", json=request)
    assert response.status_code == 200, response.text
    return [json.loads(row) for row in response.text.splitlines()]


def test_profile_aware_audit_of_flac_and_mp3(client, settings, make_flac):
    source = settings.source / "Acquisti" / "Album"
    make_flac(
        source / "01.flac",
        [
            ("ARTIST", "アリア"),
            ("ARTIST_INTL", "Aria"),
            ("ALBUM", "Album"),
            ("TITLE", "風"),
            ("TITLE_INTL", "Wind"),
            ("TRACKNUMBER", "01"),
            ("TRACKTOTAL", "01"),
            ("DATE", "2024-12-14"),
            ("SYNCEDLYRICS", "[00:00.00]Intro"),
            ("GENRE", "Jazz"),
            ("GENRE", "Ambient"),
        ],
        jpeg_bytes(size=(256, 256)),
    )
    open_ws(client)
    initial_src = hash_tree(settings.source)
    profile = std_profile(client)
    encoder = client.get("/api/encoder-profiles").json()[0]
    response = client.put(
        f"/api/encoder-profiles/{encoder['id']}",
        json={
            **encoder,
            "id3_version": "2.3",
            "id3v1": True,
        },
    )
    assert response.status_code == 200, response.text
    response = client.put(
        f"/api/export-profiles/{profile['id']}",
        json={
            **profile,
            "flac": {**profile["flac"], "intl_titles": "off_both"},
            "mp3": {
                **profile["mp3"],
                "intl_titles": "intl_keep",
                "cover_mode": "max",
                "cover_max_px": 128,
            },
        },
    )
    assert response.status_code == 200, response.text
    profile = response.json()
    first, request = make_plan(client, profile, ["flac", "mp3"])
    missing = audit(client, request)
    assert {row["state"] for row in missing} == {"missing"}
    assert all(row["safe_preview"] for row in missing)
    run = run_export(client, first)
    assert run["totals"]["verified"] >= 2, run
    assert client.post("/api/export/plan/audit", json=request).status_code == 409

    plan, request = make_plan(client, profile, ["flac", "mp3"])
    files = {
        item["destination"]: Path(plan["bases"][item["destination"]]) / item["path"]
        for item in plan["items"]
    }
    assert files["flac"].name.endswith("風.flac")
    assert files["mp3"].name.endswith("Wind.mp3")
    before = {dest: hash_tree(path.parent) for dest, path in files.items()}
    rows = audit(client, request)
    assert {row["state"] for row in rows} == {"match"}, rows
    assert all(row["differences"] == [] and row["audio"] == "match" for row in rows)
    assert {dest: hash_tree(path.parent) for dest, path in files.items()} == before
    assert hash_tree(settings.source) == initial_src

    changed = client.post(
        "/api/tracks/edit",
        json={
            "items": [
                {
                    "track_id": rows[0]["track_id"],
                    "ops": [
                        {"op": "set", "key": "GENRE", "values": ["Current workspace genre"]},
                    ],
                }
            ]
        },
    )
    assert changed.status_code == 200, changed.text
    _, updated_request = make_plan(client, profile, ["flac", "mp3"])
    updated = audit(client, updated_request)
    assert all(row["state"] == "tags" and row["owned"] and row["safe_preview"] for row in updated)
    assert client.post("/api/workspace/undo").status_code == 200

    flac = FLAC(files["flac"])
    flac["GENRE"] = ["Other"]
    flac.save()
    mp3 = ID3(files["mp3"], translate=False)
    mp3.setall("TIT2", [TIT2(encoding=1, text=["Wrong title"])])
    mp3.save(files["mp3"], v2_version=3, v1=2)
    result = {row["destination"]: row for row in audit(client, request)}
    assert result["flac"]["state"] == "tags" and result["flac"]["safe_preview"]
    assert result["flac"]["differences"] == [
        {"key": "GENRE", "expected": ["Ambient", "Jazz"], "actual": ["Other"]}
    ]
    assert result["mp3"]["state"] == "tags" and not result["mp3"]["safe_preview"]
    assert {"key": "TIT2", "expected": ["Wind"], "actual": ["Wrong title"]} in result["mp3"][
        "differences"
    ]
    assert result["mp3"]["audio"] == "unverified"


def test_audit_distinguishes_previous_paths_and_dynamic_gain(client, settings, make_flac):
    make_flac(
        settings.source / "Acquisti" / "Album" / "01.flac",
        [
            ("ARTIST", "Aria"),
            ("ALBUM", "Night"),
            ("TITLE", "Opening"),
            ("TRACKNUMBER", "01"),
        ],
    )
    open_ws(client)
    profile = std_profile(client)
    configure = f"/api/export-profiles/{profile['id']}"
    response = client.put(
        configure, json={**profile, "flac": {**profile["flac"], "replaygain": "track"}}
    )
    assert response.status_code == 200, response.text
    profile = response.json()
    first, _ = make_plan(client, profile, ["flac"])
    assert run_export(client, first)["totals"]["verified"] >= 1
    _, request = make_plan(client, profile, ["flac"])
    [row] = audit(client, request)
    assert row["gain_unverified"] and row["state"] == "unknown" and not row["differences"]

    response = client.put(
        configure,
        json={
            **profile,
            "flac": {**profile["flac"], "template": "{artist}/{album}/New {track:02}. {title}"},
        },
    )
    assert response.status_code == 200, response.text
    _, request = make_plan(client, response.json(), ["flac"])
    [row] = audit(client, request)
    assert row["state"] == "stale"
    assert row["previous_path"] == first["items"][0]["path"]
    assert not row["safe_preview"]
    assert (settings.export_flac / row["previous_path"]).is_file()
    assert not (settings.export_flac / row["path"]).exists()
