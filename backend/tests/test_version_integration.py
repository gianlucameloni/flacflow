import pytest
from conftest import hash_tree, jpeg_bytes
from test_export import open_ws, std_profile

from flacflow.core.artist_credits import Credit, layout_key
from flacflow.core.version_integration import _automatic_pairs
from flacflow.db.models import Track


def test_matches_require_unique_title_and_nearby_duration():
    def track(tid, title, disc, position, duration):
        return Track(
            id=tid,
            duration=duration,
            current_tags={
                "TITLE": [title],
                "DISCNUMBER": [str(disc)],
                "TRACKNUMBER": [str(position)],
            },
        )

    targets = [
        track(1, "Opening", 1, 1, 120),
        track(2, "Correct title", 1, 2, 120),
        track(3, "Duplicate", 1, 3, 120),
        track(4, "Finale", 2, 1, 210),
        track(5, "Edit", 3, 1, 90),
        track(6, "Same", 3, 2, 19.5),
    ]
    donors = [
        track(11, "ＯＰＥＮＩＮＧ", 1, 1, 119),
        track(12, "Different title", 1, 2, 120),
        track(13, "Duplicate", 1, 5, 120),
        track(14, "Duplicate", 1, 6, 120),
        track(15, "Finale", 2, 2, 209),
        track(16, "Edit", 3, 1, 190),
        track(17, "Same", 1, 2, 20),
        track(18, "Same", 3, 2, 20),
    ]
    assert _automatic_pairs(targets, donors, {}) == {1: 11, 4: 15, 6: 18}
    assert _automatic_pairs(targets, donors, {1: None, 2: 15}) == {6: 18}


@pytest.mark.parametrize("manual", [False, True])
def test_integration_preview_apply_and_undo(client, settings, make_flac, manual):
    root = settings.source / "Acquisti"
    audio = root / "Audio"
    donor = root / "Metadata"
    credit = Credit("陣内一真, RADWIMPS", [1], ["Kazuma Jinnouchi", ""])
    shared = [("ALBUM", "Album X"), ("ARTIST", credit.original), ("ALBUMARTIST", "Band")]
    make_flac(
        audio / "01.flac",
        [*shared, ("TITLE", "Opening"), ("TRACKNUMBER", "01"), ("DATE", "2024"), ("MOOD", "Calm")],
        cover=jpeg_bytes(),
    )
    make_flac(audio / "02.flac", [*shared, ("TITLE", "Other title"), ("TRACKNUMBER", "02")])
    make_flac(
        donor / "01.flac",
        [
            *shared,
            ("TITLE", "Opening"),
            ("TRACKNUMBER", "07"),
            ("BARCODE", "0123456789"),
            ("CATALOGNUMBER", "CAT-1"),
            ("CATNO", "CAT-1"),
            ("ALBUMVERSION", "Deluxe"),
            ("LABEL", "Label"),
            ("DATE", "2025"),
            ("MOOD", "Fast"),
            ("GENRE", "Soundtrack"),
            ("ARTIST_INTL", credit.alternate),
            ("ARTIST_ORIGINAL", credit.original),
            (layout_key("ARTIST"), credit.serialized()),
            ("REPLAYGAIN_TRACK_GAIN", "1.0 dB"),
        ],
    )
    make_flac(donor / "02.flac", [*shared, ("TITLE", "Different title"), ("TRACKNUMBER", "02")])
    (donor / "cover.jpg").write_bytes(jpeg_bytes((20, 200, 30)))
    original = hash_tree(root)

    open_ws(client)
    albums = {album["folder_rel"]: album["id"] for album in client.get("/api/albums").json()}
    selected, alternate = albums["Acquisti/Audio"], albums["Acquisti/Metadata"]
    version = client.get("/api/workspace/versions").json()
    if manual:
        version = client.post("/api/workspace/versions/compare", json={
            "workspace_id": version["workspace_id"], "album_ids": [selected, alternate],
        }).json()
    base = dict(
        manual_ids=[selected, alternate] if manual else None,
        workspace_id=version["workspace_id"],
        group=version["groups"][0]["token"],
        audio_album_id=selected,
        donor_album_id=alternate,
    )
    preview_path = "/api/workspace/versions/integration/preview"
    apply_path = "/api/workspace/versions/integration/apply"

    def preview(body):
        response = client.post(preview_path, json=body)
        assert response.status_code == 200, response.text
        return response.json()

    first = preview(base)
    opened, unmatched = first["tracks"]
    tid = opened["id"]
    fields = {field["key"]: field for field in opened["fields"]}
    assert opened["match"] == "auto" and unmatched["match"] == "unresolved"
    assert fields["GENRE"]["category"] == "missing"
    assert fields["MOOD"]["category"] == "conflict"
    assert {fields[key]["category"] for key in ("DATE", "BARCODE", "CATALOGNUMBER", "LABEL", "ALBUMVERSION", "CATNO")} == {
        "edition"
    }
    assert "TRACKNUMBER" not in fields and "REPLAYGAIN_TRACK_GAIN" not in fields
    assert first["cover"]["file"].endswith("/cover.jpg")
    assert (
        client.post(
            preview_path,
            json={
                **base,
                "mapping": {tid: opened["donor_id"], unmatched["id"]: opened["donor_id"]},
            },
        ).status_code
        == 409
    )
    chosen = {**base, "fields": {tid: ["GENRE", "MOOD", "ARTIST", "LABEL"]}, "take_cover": True}
    assert not preview(chosen)["ready"]
    chosen["mapping"] = {unmatched["id"]: None}
    final = preview(chosen)
    assert final["ready"] and final["excluded_album_ids"] == [alternate]
    assert final["tracks"][1]["match"] == "keep"
    assert final["tracks"][0]["names"]["ARTIST"] == {
        "original": [credit.original],
        "international": [credit.alternate],
        "combined": ["陣内一真 (Kazuma Jinnouchi), RADWIMPS"],
    }
    assert {field["key"]: field["source"] for field in final["tracks"][0]["fields"]}[
        "DATE"
    ] == "audio"
    assert client.get("/api/workspace").json()["can_undo"] is False
    assert client.post(apply_path, json={**chosen, "token": first["token"]}).status_code == 409

    response = client.post(apply_path, json={**chosen, "token": final["token"]})
    assert response.status_code == 200, response.text
    assert response.json()["changeset"]["seq"] == 1

    def track_state(album):
        return client.get(f"/api/albums/{album}/tracks").json()["tracks"]

    tracks = track_state(selected)
    assert tracks[0]["tags"]["TRACKNUMBER"] == ["01"]
    assert tracks[0]["tags"]["DATE"] == ["2024"]
    assert tracks[0]["tags"]["MOOD"] == ["Fast"]
    assert tracks[0]["tags"]["LABEL"] == ["Label"]
    assert tracks[0]["tags"]["ARTIST_ORIGINAL"] == [credit.original]
    assert "BARCODE" not in tracks[0]["tags"]
    assert tracks[1]["tags"]["TITLE"] == ["Other title"]
    assert [t["pictures"][0]["hash"] for t in tracks] == [first["cover"]["hash"]] * 2
    assert next(t for t in track_state(alternate) if t["id"] == opened["donor_id"])["tags"][
        "TRACKNUMBER"
    ] == ["07"]
    plan = client.post(
        "/api/export/plan", json={"profile_id": std_profile(client)["id"], "destinations": ["flac"]}
    )
    assert plan.json()["album_ids"] == [selected]
    assert all(
        item["track_id"] in {track["id"] for track in tracks} for item in plan.json()["items"]
    )
    assert hash_tree(root) == original

    assert client.post("/api/workspace/undo").status_code == 200
    assert client.get("/api/workspace/versions").json()["groups"]
    tracks = track_state(selected)
    assert tracks[0]["tags"]["MOOD"] == ["Calm"]
    assert "ARTIST_INTL" not in tracks[0]["tags"]
    assert tracks[0]["pictures"][0]["hash"] != first["cover"]["hash"]
    assert tracks[1]["pictures"] == []
    assert client.post("/api/workspace/redo").status_code == 200
    assert client.get("/api/workspace/versions").json()["groups"] == []
    assert track_state(selected)[0]["tags"]["ARTIST_INTL"] == [credit.alternate]
    assert hash_tree(root) == original
