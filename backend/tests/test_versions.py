import shutil

from conftest import hash_tree, jpeg_bytes
from sqlmodel import Session
from test_export import open_ws, std_profile

from flacflow.core.versions import _matches, review
from flacflow.db.models import AlbumRelease, Track, Workspace


def track(name="", digest=None, **tags):
    data = {"ARTIST": "Yuki", "ALBUM": name, **tags}
    return Track(
        current_tags={k: [v] for k, v in data.items()},
        duration=120,
        audio_md5=digest,
        sample_rate=44100,
        bit_depth=16,
        channels=2,
    )


def test_dont_infer_transitive_matches():
    a, b, c = track("other", "a" * 32), track("Ａlbum X", "a" * 32), track(" album  x ")
    c.duration += 4
    assert _matches({1: [a], 2: [b], 3: [c]}, {}) == [
        {"album_ids": [1, 2], "reasons": ["audio", "durations"]},
        {"album_ids": [2, 3], "reasons": ["metadata"]},
    ]
    c.current_tags = {}
    assert len(_matches({1: [a], 2: [b], 3: [c]}, {})) == 1


def test_audio_requires_complete_matching_multiset_and_formats():
    a, b = track(digest="a" * 32), track(digest="b" * 32)
    assert _matches({1: [a, b], 2: [b, a]}, {})
    assert not _matches({1: [a, b, b], 2: [b, a, a]}, {})
    for digest in (None, "0" * 32, "bad"):
        unknown = track(digest=digest)
        assert not _matches({1: [a, unknown], 2: [a, unknown]}, {})
    b.audio_md5 = a.audio_md5
    b.sample_rate *= 2
    assert not _matches({1: [a], 2: [b]}, {})
    b.sample_rate = a.sample_rate
    b.lossy = True
    assert not _matches({1: [a], 2: [b]}, {})


def test_shared_references_are_independent():
    mbid = "01234567-abcd-0123-4567-0123456789ab"
    a = track(
        MUSICBRAINZ_ALBUMID=mbid,
        MUSICBRAINZ_RELEASEGROUPID=mbid,
        BARCODE="0123456789",
        TITLE="Intro",
    )
    albums = {1: [a], 2: [a]}
    assert _matches(albums, dict.fromkeys(albums, "discogs:42"))[0]["reasons"] == [
        "release",
        "group",
        "selection",
        "barcode",
        "durations",
    ]
    assert "selection" in _matches(albums, dict.fromkeys(albums, "itunes:42"))[0]["reasons"]


def test_two_purchases(client, settings, make_flac):
    root = settings.source / "Acquisti"
    src = make_flac(root / "OTOTOY/Album X/01.flac", [("ARTIST", "Yuki"), ("ALBUM", "Album X")])
    dest = root / "Qobuz/Yuki/Album X/01.flac"
    dest.parent.mkdir(parents=True)
    shutil.copyfile(src, dest)
    make_flac(root / "Unrelated/01.flac", [("ALBUM", "Other")])
    make_flac(root / "Unrelated/02.flac", [("ALBUM", "Other")])
    open_ws(client)
    data = client.get("/api/workspace/versions").json()
    assert len(data["groups"]) == 1
    assert data["groups"][0]["reasons"] == ["audio", "metadata", "durations"]
    assert not data["groups"][0]["titles_now_match"]
    assert len(data["albums"]) == 2
    for album in data["albums"].values():
        assert album["bytes"] == src.stat().st_size
        assert album["tracks"][0]["audio"] == 1


def test_copy_decision_only_gates_affected_albums(client, settings, make_flac):
    root = settings.source / "Acquisti"
    tags = [("ARTIST", "Yuki"), ("ALBUMARTIST", "Yuki"), ("ALBUM", "Album X"),
            ("TITLE", "Intro"), ("TRACKNUMBER", "1")]
    make_flac(root / "OTOTOY/Album X/01.flac", [*tags, ("DATE", "2024")], jpeg_bytes())
    make_flac(root / "Qobuz/Album X/01.flac", [*tags, ("DATE", "2025")])
    make_flac(root / "Other/01.flac", [("ALBUM", "Other"), ("TITLE", "First")])
    make_flac(root / "Other/02.flac", [("ALBUM", "Other"), ("TITLE", "Second")])
    original = hash_tree(root)
    open_ws(client)
    data = client.get("/api/workspace/versions").json()
    (group,) = data["groups"]
    chosen, excluded = group["album_ids"]
    assert data["albums"][str(chosen)]["tags"]["DATE"] == ["2024"]
    assert data["albums"][str(chosen)]["cover"] == [64, 64]
    assert data["albums"][str(excluded)]["tags"]["DATE"] == ["2025"]
    albums = client.get("/api/albums").json()
    other = next(a["id"] for a in albums if a["name"] == "Other")
    track = client.get(f"/api/albums/{chosen}/tracks").json()["tracks"][0]["id"]
    pipe = {"track_ids": [track]}
    export = {"profile_id": std_profile(client)["id"], "destinations": ["flac"]}
    assert client.post("/api/pipeline/preview", json={"album_ids": [other]}).status_code == 200
    assert client.post("/api/export/plan", json={**export, "album_ids": [other]}).status_code == 200
    for url, body in [
        ("/api/pipeline/preview", pipe),
        ("/api/pipeline/apply", {**pipe, "token": "bypass"}),
        ("/api/export/plan", export),
        ("/api/export/runs", {**export, "token": "bypass"}),
    ]:
        r = client.post(url, json=body)
        assert r.status_code == 409 and r.json(raw=True)["detail"]["code"] == "versions.pending"

    choice = {"workspace_id": data["workspace_id"], "action": "choose", "token": group["token"], "album_id": chosen}
    stale = client.post("/api/workspace/versions", json={**choice, "workspace_id": data["workspace_id"] + 1})
    assert stale.status_code == 409
    assert client.post("/api/workspace/versions", json=choice).status_code == 204
    assert client.post("/api/workspace/versions", json=choice).status_code == 409
    assert client.get("/api/workspace/versions").json()["groups"] == []
    assert client.post("/api/pipeline/preview", json=pipe).status_code == 200
    assert client.post("/api/export/plan", json={**export, "album_ids": [excluded]}).status_code == 409
    album_ids = client.post("/api/export/plan", json=export).json()["album_ids"]
    assert set(album_ids) == {other, chosen}
    assert hash_tree(root) == original

    restore = {"workspace_id": data["workspace_id"], "action": "restore", "album_id": excluded}
    assert client.post("/api/workspace/versions", json=restore).status_code == 204
    assert client.post("/api/export/plan", json=export).status_code == 409
    distinct = {"workspace_id": data["workspace_id"], "action": "distinct", "token": group["token"]}
    assert client.post("/api/workspace/versions", json=distinct).status_code == 204
    assert set(client.post("/api/export/plan", json=export).json()["album_ids"]) == {other, chosen, excluded}


def test_keep_distinct_applies_to_the_compared_pair(client, settings, make_flac):
    tags = [("ALBUMARTIST", "Yuki"), ("ALBUM", "Album X")]
    for folder in ("First", "Second", "Third"):
        make_flac(settings.source / "Acquisti" / folder / "01.flac", tags)
    open_ws(client)
    with Session(client.app.state.engine) as session:
        ws = session.get(Workspace, 1)
        initial = review(session, ws)
        first, second, third = next(iter(initial.matches))["album_ids"]
        for aid in (first, second):
            session.add(AlbumRelease(workspace_id=ws.id, album_id=aid, release="itunes:42"))
        session.commit()
        pair = next(group for group in review(session, ws).matches if group["album_ids"] == [first, second])
        assert "selection" in pair["reasons"]
    distinct = {"workspace_id": ws.id, "token": pair["token"], "action": "distinct"}
    assert client.post("/api/workspace/versions", json=distinct).status_code == 204
    assert {tuple(group["album_ids"]) for group in client.get("/api/workspace/versions").json()["groups"]} == {
        (first, third), (second, third),
    }


def test_grouping_in_one_source_folder_does_not_create_purchase_copies(client, settings, make_flac):
    folder = settings.source / "Acquisti" / "Source"
    for key in ("01234567-abcd-0123-4567-0123456789ab", "01234567-abcd-0123-4567-0123456789ac"):
        make_flac(folder / f"{key}.flac", [("ALBUMARTIST", "Yuki"), ("ALBUM", "Album X"), ("MUSICBRAINZ_ALBUMID", key)])
    open_ws(client)
    with Session(client.app.state.engine) as session:
        ws = session.get(Workspace, 1)
        initial = review(session, ws)
        assert len(initial.members) == 1
        assert initial.pending == set()
    preview = client.post("/api/workspace/grouping/preview", json={"mode": "tags"}).json()
    response = client.post("/api/workspace/grouping", json={"mode": "tags", "token": preview["token"]})
    assert response.status_code == 200, response.text
    assert len(client.get("/api/albums").json()) == 2
    assert client.get("/api/workspace/versions").json()["groups"] == []
    preview = client.post("/api/workspace/grouping/preview", json={"mode": "folder"}).json()
    response = client.post("/api/workspace/grouping", json={"mode": "folder", "token": preview["token"]})
    assert response.status_code == 200, response.text
    assert len(client.get("/api/albums").json()) == 1


def test_titles_match_only_after_rules(client, settings, make_flac):
    root = settings.source / "Acquisti"
    for store, suffix in (("Qobuz", " (Explicit)"), ("Tidal", "")):
        make_flac(root / store / "01.flac", [("ARTIST", "Billie Eilish"), ("ALBUM", "Happier Than Ever" + suffix)])
    originals = hash_tree(root)
    open_ws(client)
    url = "/api/workspace/versions"
    assert client.get(url).json()["groups"] == []
    rule = next(r for r in client.get("/api/providers").json()["common"] if r["type"] == "strip_patterns")
    params = {"patterns": ["(Explicit)"], "pattern_tags": [["ALBUM"]]}
    assert client.patch(f"/api/rules/{rule['id']}", json={"params": params}).is_success

    def apply(ids):
        body = {"album_ids": ids}
        preview = client.post("/api/pipeline/preview", json=body).json()
        assert client.post("/api/pipeline/apply", json={**body, "token": preview["token"]}).is_success

    albums = client.get("/api/albums").json()
    apply([a["id"] for a in albums])
    data = client.get(url).json()
    group, = data["groups"]
    assert group["titles_now_match"]
    chosen = next(a["id"] for a in albums if "Qobuz" in a["folder_rel"])
    choice = dict(action="choose", workspace_id=data["workspace_id"], token=group["token"], album_id=chosen)
    assert client.post(url, json=choice).status_code == 204
    apply([chosen])
    assert client.get(url).json()["groups"] == []
    assert hash_tree(root) == originals


def test_manual_versions_only_affect_selected_albums(client, settings, make_flac):
    root = settings.source / "Acquisti"
    for folder, title in [("A", "Album"), ("B", "Album (Deluxe)"), ("C", "Album"), ("D", "Live")]:
        tags = [("ARTIST", "Band"), ("ALBUM", title)]
        make_flac(root / folder / "01.flac", [*tags, ("TITLE", "Intro")])
        if folder == "B":
            make_flac(root / folder / "02.flac", [*tags, ("TITLE", "Bonus")])
    original = hash_tree(root)
    open_ws(client)
    url = "/api/workspace/versions"
    auto = client.get(url).json()
    ws = {"workspace_id": auto["workspace_id"]}
    ids = {a["folder_rel"]: a["id"] for a in client.get("/api/albums").json()}
    a, b, c, d = (ids[f"Acquisti/{folder}"] for folder in "ABCD")

    def compare(*selected):
        return client.post(url + "/compare", json={**ws, "album_ids": list(selected)})

    assert compare(a, a).status_code == 409
    assert compare(a, max(ids.values()) + 1).status_code == 409
    pair = compare(a, b).json()
    assert len(pair["albums"][str(b)]["tracks"]) == 2
    assert pair["groups"][0]["manual"]
    assert client.get(url).json() == auto
    choice = {**ws, "manual_ids": [a, b], "token": pair["groups"][0]["token"], "action": "choose", "album_id": a}
    assert client.post(url, json={**choice, "album_id": c}).status_code == 409
    assert client.post(url, json={**choice, "manual_ids": [a, b, c]}).status_code == 409
    assert client.post(url, json=choice).status_code == 204
    assert compare(a, b).status_code == 409
    assert client.post(url, json=choice).status_code == 409
    assert client.get(url).json()["groups"] == auto["groups"]
    assert client.post(url, json={**ws, "action": "restore", "album_id": b}).status_code == 204

    triple = compare(a, b, d).json()["groups"][0]
    assert client.post(url, json={**choice, "manual_ids": [a, b, d], "token": triple["token"],
                                  "album_id": b}).status_code == 204
    assert client.post("/api/pipeline/preview", json={"album_ids": [a]}).status_code == 409
    assert client.post("/api/pipeline/preview", json={"album_ids": [b]}).status_code == 200
    export = {"profile_id": std_profile(client)["id"], "destinations": ["flac"]}
    assert set(client.post("/api/export/plan", json=export).json()["album_ids"]) == {b, c}
    assert hash_tree(root) == original
