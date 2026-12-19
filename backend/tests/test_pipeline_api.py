from __future__ import annotations

import pytest
from conftest import hash_tree, jpeg_bytes, wait_loaded
from sqlmodel import Session

from flacflow.core.providers import seed_providers
from flacflow.core.rules import REGISTRY
from flacflow.db.session import make_engine, run_migrations


@pytest.fixture
def store(settings, make_flac):
    """Sample-like store library: OTOTOY (2 discs in one folder), Bandcamp, HDtracks, Qobuz."""
    s = settings.source / "Acquisti"
    cover = jpeg_bytes()
    for disc, titles in {1: ["Opening", "Harbor"], 2: ["Return", "Fade"]}.items():
        for n, title in enumerate(titles, 1):
            make_flac(
                s / "2026-12 OTOTOY" / "Night Signals" / f"{disc}_{n:02d}_{title}.flac",
                [
                    ("Artist", "Yuki Tanaka"),
                    ("ALBUM", "Night Signals"),
                    ("TITLE", f"{title} (Album Version)" if n == 2 else title),
                    ("COMMENT", "junk"),
                    ("DATE", "2026-11-20"),
                ],
                cover=cover,
            )
    for n, title in enumerate(["Low Tide", "Lanterns"], 1):
        make_flac(
            s / "Bandcamp" / "Glass Harbor - Tidal Maps" / f"Glass Harbor - Tidal Maps - {n:02d} {title}.flac",
            [("artist", "Glass Harbor"), ("Album", "Tidal Maps"), ("TRACKNUMBER", f"{n}/2")],
        )
    for n, title in enumerate(["Prism", "Refraction", "Afterimage"], 1):
        make_flac(
            s / "HDtracks" / "Aria Nova - Spectrum" / f"{n:02d} - {title} (192kHz24bit).flac",
            [("ARTIST", "Aria Nova"), ("ALBUM", "Spectrum"), ("TITLE", f"{title} (192kHz24bit)"), ("TRACKNUMBER", str(n))],
        )
    for n in (1, 2):
        make_flac(
            s / "Qobuz" / "Marlowe - Live" / f"Set {n}.flac",
            [("ARTIST", "Marlowe"), ("ALBUM", "Live"), ("TITLE", f"Set {n}"), ("TRACKNUMBER", str(n))],
        )
    return s


def open_ws(client):
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    return wait_loaded(client)


def albums_by_name(client):
    return {a["folder_name"]: a for a in client.get("/api/albums").json()}


def providers_by_name(client):
    return {p["name"]: p for p in client.get("/api/providers").json()["providers"]}


def tracks_of(client, album_id):
    return client.get(f"/api/albums/{album_id}/tracks").json()["tracks"]


# ---------------------------------------------------------------- seeds


def test_seeds(client):
    data = client.get("/api/providers").json()
    assert [p["name"] for p in data["providers"]] == ["OTOTOY", "Bandcamp", "HDtracks", "Qobuz"]
    by = {p["name"]: p for p in data["providers"]}
    assert [r["type"] for r in by["Qobuz"]["rules"]] == []
    assert by["OTOTOY"]["rules"][0]["params"]["pattern"] == r"^(?P<disc>\d+)_(?P<track>\d+)_(?P<title>.+)$"
    assert by["OTOTOY"]["rules"][0]["params"]["mode"] == "only_if_empty"
    assert all(p["use_common"] for p in data["providers"])
    common = data["common"]
    assert [r["type"] for r in common] == ["normalize_unicode", "normalize_keys", "split_total", "strip_patterns", "compilation", "normalize_date", "tag_whitelist", "compute_totals", "sort_tags", "check_consistency", "check_required"]
    assert " (Album Version (With Interlude))" in common[3]["params"]["patterns"]
    assert common[3]["params"]["tags"] == ["TITLE"]
    assert "TRACKTOTAL" in common[6]["params"]["tags"] and "COMPILATION" in common[6]["params"]["tags"]


def test_seed_only_when_empty(settings):
    engine = make_engine(settings.db_path)
    run_migrations(engine)
    assert seed_providers(engine) is True
    assert seed_providers(engine) is False
    with Session(engine) as s:
        from sqlmodel import select

        from flacflow.db.models import Provider

        assert len(s.exec(select(Provider)).all()) == 4
    engine.dispose()


def test_rule_types_endpoint(client):
    types = client.get("/api/rule-types").json()
    assert {t["type"] for t in types} == set(REGISTRY)
    assert all("fields" in t for t in types)


# ---------------------------------------------------------------- suggestions / assignment


def test_suggestions_on_store_samples(client, store):
    open_ws(client)
    albums = albums_by_name(client)
    assert albums["Night Signals"]["suggested_provider_name"] == "OTOTOY"
    assert albums["Glass Harbor - Tidal Maps"]["suggested_provider_name"] == "Bandcamp"
    assert albums["Aria Nova - Spectrum"]["suggested_provider_name"] == "HDtracks"
    assert albums["Marlowe - Live"]["suggested_provider_id"] is None
    assert albums["Night Signals"]["suggestion_score"] == 0.5  # file names alone: below the threshold
    assert albums["Night Signals"]["suggestion_reason"]
    assert all(a["provider_id"] is None for a in albums.values())  # not certain: only suggested

    ids = [albums["Night Signals"]["id"]]
    r = client.post("/api/albums/assign-provider", json={"use_suggestions": True, "album_ids": ids})
    assert r.json() == {"changed": 1}
    albums = albums_by_name(client)
    assert albums["Night Signals"]["provider_name"] == "OTOTOY"
    assert albums["Night Signals"]["provider_reason"] is None  # accepted by the user: not "assegnato in automatico"
    assert albums["Aria Nova - Spectrum"]["provider_id"] is None
    r = client.post("/api/albums/assign-provider", json={"use_suggestions": True})
    assert r.json() == {"changed": 2}
    pid = providers_by_name(client)["Qobuz"]["id"]
    assert client.post("/api/albums/assign-provider", json={"provider_id": pid}).json() == {"changed": 4}
    assert all(a["provider_name"] == "Qobuz" for a in albums_by_name(client).values())
    assert client.post("/api/albums/assign-provider", json={"provider_id": 9999}).status_code == 404


def test_tie_gives_no_suggestion(client, store):
    pb = providers_by_name(client)
    client.post(f"/api/providers/{pb['OTOTOY']['id']}/duplicate")
    open_ws(client)
    assert albums_by_name(client)["Night Signals"]["suggested_provider_id"] is None


def test_hint_suggestion(client, store):
    pb = providers_by_name(client)
    r = client.patch(
        f"/api/providers/{pb['Qobuz']['id']}", json={"hints": {"path_regex": "qobuz", "tag_key": "", "tag_regex": ""}}
    )
    assert r.status_code == 200
    open_ws(client)
    assert albums_by_name(client)["Marlowe - Live"]["suggested_provider_name"] == "Qobuz"


# ---------------------------------------------------------------- run pipeline


def test_ototoy_pipeline_apply_undo_and_sources_untouched(client, store, settings):
    before_tree = hash_tree(settings.source)
    open_ws(client)
    albums = albums_by_name(client)
    night = albums["Night Signals"]
    client.post("/api/albums/assign-provider", json={"use_suggestions": True})
    orig = tracks_of(client, night["id"])
    assert all("DISCNUMBER" not in t["tags"] for t in orig)

    r = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]]})
    assert r.status_code == 200, r.text
    prev = r.json()
    assert prev["changed_tracks"] == 4 and len(prev["albums"]) == 1
    a = prev["albums"][0]
    assert a["provider_name"] == "OTOTOY"
    diff = {t["filename"]: {e["key"]: e for e in t["tags"]} for t in a["tracks"]}
    first = diff["1_01_Opening.flac"]
    assert first["ARTIST"]["old_key"] == "Artist" and first["ARTIST"]["kind"] == "changed"
    assert first["DISCNUMBER"]["kind"] == "added" and first["DISCNUMBER"]["new"] == ["1"]
    assert first["COMMENT"]["kind"] == "removed"
    assert diff["2_02_Fade.flac"]["TITLE"]["new"] == ["Fade"]  # (Album Version) stripped
    assert diff["2_01_Return.flac"]["TRACKNUMBER"]["new"] == ["1"]
    # compute_totals (Common) fills the missing totals: 2 tracks per disc, 2 discs
    assert first["TRACKTOTAL"]["kind"] == "added" and first["TRACKTOTAL"]["new"] == ["2"]
    assert first["DISCTOTAL"]["kind"] == "added" and first["DISCTOTAL"]["new"] == ["2"]
    # ALBUMARTIST (the shared main artist) is filled too, so check_required has nothing left to report
    assert first["ALBUMARTIST"]["kind"] == "added"
    assert not any(w["rule"] == "check_required" for w in a["warnings"])

    # preview has no side effect
    assert [t["tags"] for t in tracks_of(client, night["id"])] == [t["tags"] for t in orig]
    ap = client.post("/api/pipeline/apply", json={"album_ids": [night["id"]], "token": prev["token"]})
    assert ap.status_code == 200, ap.text
    assert ap.json()["changeset"]["label"].startswith("Regole OTOTOY")
    assert ap.json()["workspace"]["undo_label"].startswith("Regole")
    new = tracks_of(client, night["id"])
    assert {t["disc"] for t in new} == {1, 2}
    assert albums_by_name(client)["Night Signals"]["disc_count"] == 2
    assert sorted(new[0]["tags"]) == [
        "ALBUM", "ALBUMARTIST", "ARTIST", "DATE", "DISCNUMBER", "DISCTOTAL", "TITLE", "TRACKNUMBER", "TRACKTOTAL",
    ]
    assert all("Artist" not in t["tags"] for t in new)

    # idempotent: second preview has no changes
    again = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]]}).json()
    assert again["changed_tracks"] == 0

    hist = client.get("/api/history").json()["items"]
    assert [h["kind"] for h in hist] == ["pipeline"]
    assert client.post("/api/workspace/undo").status_code == 200
    assert [t["tags"] for t in tracks_of(client, night["id"])] == [t["tags"] for t in orig]
    assert client.post("/api/workspace/redo").status_code == 200
    assert {t["disc"] for t in tracks_of(client, night["id"])} == {1, 2}

    assert hash_tree(settings.source) == before_tree


def test_stale_preview_returns_409(client, store):
    open_ws(client)
    night = albums_by_name(client)["Night Signals"]
    client.post("/api/albums/assign-provider", json={"use_suggestions": True})
    prev = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]]}).json()
    tid = tracks_of(client, night["id"])[0]["id"]
    r = client.patch("/api/tracks/tags", json={"track_ids": [tid], "ops": [{"op": "set", "key": "GENRE", "values": ["x"]}]})
    assert r.status_code == 200
    ap = client.post("/api/pipeline/apply", json={"album_ids": [night["id"]], "token": prev["token"]})
    assert ap.status_code == 409
    fresh = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]]}).json()
    assert client.post("/api/pipeline/apply", json={"album_ids": [night["id"]], "token": fresh["token"]}).status_code == 200


def test_stale_when_pipeline_or_provider_changes(client, store):
    open_ws(client)
    night = albums_by_name(client)["Night Signals"]
    client.post("/api/albums/assign-provider", json={"use_suggestions": True})
    prev = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]]}).json()
    common = client.get("/api/providers").json()["common"]
    client.patch(f"/api/rules/{common[0]['id']}", json={"enabled": False})
    body = {"album_ids": [night["id"]], "token": prev["token"]}
    assert client.post("/api/pipeline/apply", json=body).status_code == 409
    assert client.post("/api/pipeline/apply", json={"album_ids": [night["id"]], "token": "bogus"}).status_code == 409


def test_cross_album_selection_only_changes_selected(client, store):
    open_ws(client)
    albums = albums_by_name(client)
    night, hd = albums["Night Signals"], albums["Aria Nova - Spectrum"]
    client.post("/api/albums/assign-provider", json={"use_suggestions": True})
    n_tracks = tracks_of(client, night["id"])
    h_tracks = tracks_of(client, hd["id"])
    sel = [n_tracks[0]["id"], n_tracks[1]["id"], h_tracks[0]["id"]]
    prev = client.post("/api/pipeline/preview", json={"track_ids": sel}).json()
    assert {a["album_id"] for a in prev["albums"]} == {night["id"], hd["id"]}
    assert sum(len(a["tracks"]) for a in prev["albums"]) == 3
    # album-level warnings for non-selected tracks are not reported
    for a in prev["albums"]:
        for w in a["warnings"]:
            assert w["track_id"] is None or w["track_id"] in sel
    assert client.post("/api/pipeline/apply", json={"track_ids": sel, "token": prev["token"]}).status_code == 200
    assert len(client.get("/api/history").json()["items"]) == 1  # ONE changeset for both albums
    n2 = tracks_of(client, night["id"])
    assert "DISCNUMBER" in n2[0]["tags"] and "DISCNUMBER" in n2[1]["tags"]
    assert "DISCNUMBER" not in n2[2]["tags"] and "Artist" in n2[2]["tags"]  # untouched
    h2 = tracks_of(client, hd["id"])
    assert h2[0]["tags"]["TITLE"] == ["Prism"] and h2[1]["tags"]["TITLE"] == ["Refraction (192kHz24bit)"]
    client.post("/api/workspace/undo")
    # compare the tags only: the background integrity check may update the status in between
    def tags(ts):
        return [(t["id"], t["tags"]) for t in ts]

    assert tags(tracks_of(client, night["id"])) == tags(n_tracks)
    assert tags(tracks_of(client, hd["id"])) == tags(h_tracks)


def test_rule_sees_whole_album_context_for_selected_subset(client, store):
    """compute_totals on a subset still counts the whole album."""
    open_ws(client)
    hd = albums_by_name(client)["Aria Nova - Spectrum"]
    tracks = tracks_of(client, hd["id"])
    pid = client.post("/api/providers", json={"name": "Totals", "use_common": False}).json()["id"]
    client.post("/api/rules", json={"provider_id": pid, "type": "compute_totals", "params": {}})
    client.post("/api/albums/assign-provider", json={"provider_id": pid, "album_ids": [hd["id"]]})
    prev = client.post("/api/pipeline/preview", json={"track_ids": [tracks[0]["id"]]}).json()
    t = prev["albums"][0]["tracks"][0]
    totals = {e["key"]: e["new"] for e in t["tags"]}
    assert totals["TRACKTOTAL"] == ["3"] and totals["DISCTOTAL"] == ["1"]  # (+ DISCNUMBER, ALBUMARTIST)
    assert totals["DISCNUMBER"] == ["1"] and totals["ALBUMARTIST"] == ["Aria Nova"]


def test_use_common_toggle_and_no_provider(client, store):
    open_ws(client)
    hd = albums_by_name(client)["Aria Nova - Spectrum"]
    pb = providers_by_name(client)
    # The suggested provider applies if none is assigned. An explicit "none" runs Common only.
    sugg = client.post("/api/pipeline/preview", json={"album_ids": [hd["id"]]}).json()
    assert sugg["albums"][0]["provider_name"] == "HDtracks"
    prev = client.post("/api/pipeline/preview", json={"album_ids": [hd["id"]], "providers": {str(hd["id"]): None}}).json()
    assert prev["albums"][0]["provider_name"] is None
    assert prev["albums"][0]["rule_types"][0] == "normalize_unicode"
    client.post("/api/albums/assign-provider", json={"provider_id": pb["HDtracks"]["id"], "album_ids": [hd["id"]]})
    on = client.post("/api/pipeline/preview", json={"album_ids": [hd["id"]]}).json()["albums"][0]
    assert on["rule_types"] == ["tag_from_path", "normalize_unicode", "normalize_keys", "split_total", "strip_patterns", "compilation", "normalize_date", "tag_whitelist", "compute_totals", "sort_tags", "check_consistency", "check_required"]
    client.patch(f"/api/providers/{pb['HDtracks']['id']}", json={"use_common": False})
    off = client.post("/api/pipeline/preview", json={"album_ids": [hd["id"]]}).json()["albums"][0]
    assert off["rule_types"] == ["tag_from_path"]
    assert off["tracks"] == []  # titles/tracks already present: nothing to do


def test_preview_requires_selection_and_workspace(client, store):
    assert client.post("/api/pipeline/preview", json={"album_ids": [1]}).status_code == 404
    open_ws(client)
    assert client.post("/api/pipeline/preview", json={}).status_code == 422


def test_strip_album_preview_matches_apply_and_leaves_sources_alone(client, store):
    from mutagen.flac import FLAC

    for path in (store / "Qobuz").rglob("*.flac"):
        source = FLAC(path)
        source["ALBUM"] = ["Happier Than Ever (Explicit)"]
        source["TITLE"] = ["Song (Explicit) (Live)"]
        source.save()
    original = hash_tree(store)
    open_ws(client)
    album = albums_by_name(client)["Marlowe - Live"]
    rule = next(r for r in client.get("/api/providers").json()["common"] if r["type"] == "strip_patterns")
    params = {"patterns": ["(Explicit)", "(Live)"], "pattern_tags": [["ALBUM"], ["TITLE"]]}
    draft = {"album_id": album["id"], "rules": [{"type": rule["type"], "params": params}]}
    diff = client.post("/api/pipeline/test", json=draft).json()
    assert len(diff["tracks"]) == 2
    for track in diff["tracks"]:
        assert {edit["key"]: edit["new"] for edit in track["tags"]} == {
            "ALBUM": ["Happier Than Ever"], "TITLE": ["Song (Explicit)"],
        }
    assert client.patch(f"/api/rules/{rule['id']}", json={"params": params}).is_success
    scope = {"album_ids": [album["id"]]}
    preview = client.post("/api/pipeline/preview", json=scope).json()
    assert albums_by_name(client)["Marlowe - Live"]["name"] == "Happier Than Ever (Explicit)"
    assert client.post("/api/pipeline/apply", json={**scope, "token": preview["token"]}).is_success
    assert albums_by_name(client)["Marlowe - Live"]["name"] == "Happier Than Ever"
    assert all(t["tags"]["TITLE"] == ["Song (Explicit)"] for t in tracks_of(client, album["id"]))
    assert hash_tree(store) == original


def test_pipeline_test_endpoint(client, store):
    open_ws(client)
    night = albums_by_name(client)["Night Signals"]
    pb = providers_by_name(client)
    r = client.post(
        "/api/pipeline/test",
        json={
            "album_id": night["id"],
            "rules": [{"type": "tag_from_path", "params": {"pattern": r"^(?P<disc>\d+)_(?P<track>\d+)_"}}],
        },
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["tracks"]) == 4
    r = client.post("/api/pipeline/test", json={"album_id": night["id"], "rules": [{"type": "tag_from_path", "params": {"pattern": "("}}]})
    assert r.json()["warnings"][0]["severity"] == "error"
    r = client.post("/api/pipeline/test", json={"album_id": night["id"], "provider_id": pb["OTOTOY"]["id"]}).json()
    assert r["provider_name"] == "OTOTOY" and len(r["tracks"]) == 4
    r = client.post("/api/pipeline/test", json={"album_id": night["id"], "common_only": True}).json()
    assert "tag_from_path" not in r["rule_types"]
    assert client.post("/api/pipeline/test", json={"album_id": night["id"]}).status_code == 422
    assert client.post("/api/pipeline/test", json={"album_id": 999, "common_only": True}).status_code == 404
    # nothing applied
    assert client.get("/api/history").json()["items"] == []


def test_album_check_warnings_badge(client, store):
    open_ws(client)
    albums = albums_by_name(client)
    night = albums["Night Signals"]
    found = {f["key"]: f for f in night["findings"]}
    assert found["tag_missing:TRACKNUMBER"]["message"] == "Tag mancante: TRACKNUMBER"
    assert found["tag_missing:TRACKNUMBER"]["tier"] == "block" and not found["tag_missing:TRACKNUMBER"]["dismissible"]
    assert found["tag_missing:TRACKNUMBER"]["action"]["type"] == "focus"
    assert len([f for f in night["findings"] if f["key"] == "tag_missing:TRACKNUMBER"]) == 1  # summary + pipeline: one
    assert albums["Marlowe - Live"]["findings"]  # missing DATE, DISCNUMBER, ...
    assert len({f["key"] for f in night["findings"]}) == len(night["findings"])
    detail = client.get(f"/api/albums/{night['id']}").json()
    assert detail["findings"] == night["findings"]
    # after the pipeline the numbering is complete -> badge shrinks
    client.post("/api/albums/assign-provider", json={"use_suggestions": True})
    prev = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]]}).json()
    client.post("/api/pipeline/apply", json={"album_ids": [night["id"]], "token": prev["token"]})
    after = albums_by_name(client)["Night Signals"]
    assert "tag_missing:TRACKNUMBER" not in {f["key"] for f in after["findings"]}


# ---------------------------------------------------------------- providers / rules CRUD


def test_provider_crud(client):
    r = client.post("/api/providers", json={"name": "Mine"})
    assert r.status_code == 201
    pid = r.json()["id"]
    assert client.post("/api/providers", json={"name": "Mine"}).status_code == 409
    assert client.post("/api/providers", json={"name": "  "}).status_code == 422
    r = client.patch(f"/api/providers/{pid}", json={"name": "Renamed", "use_common": False, "hints": {"folder_regex": "x+"}})
    assert r.json()["name"] == "Renamed" and r.json()["use_common"] is False and r.json()["hints"]["folder_regex"] == "x+"
    assert client.patch(f"/api/providers/{pid}", json={"hints": {"folder_regex": "("}}).status_code == 422
    assert client.patch(f"/api/providers/{pid}", json={"name": "OTOTOY"}).status_code == 409
    d = client.post(f"/api/providers/{providers_by_name(client)['OTOTOY']['id']}/duplicate").json()
    assert d["name"] == "OTOTOY (copia)" and len(d["rules"]) == 1 and d["rules"][0]["id"]
    d2 = client.post(f"/api/providers/{providers_by_name(client)['OTOTOY']['id']}/duplicate").json()
    assert d2["name"] == "OTOTOY (copia) 2"
    assert client.delete(f"/api/providers/{d['id']}").status_code == 204
    assert client.delete(f"/api/providers/{d['id']}").status_code == 404
    assert d["name"] not in providers_by_name(client)


def test_delete_provider_unassigns_albums(client, store):
    open_ws(client)
    pid = providers_by_name(client)["OTOTOY"]["id"]
    client.post("/api/albums/assign-provider", json={"use_suggestions": True})
    assert albums_by_name(client)["Night Signals"]["provider_id"] == pid
    assert client.delete(f"/api/providers/{pid}").status_code == 204
    assert albums_by_name(client)["Night Signals"]["provider_id"] is None


def test_rule_crud_and_reorder(client):
    pid = client.post("/api/providers", json={"name": "P"}).json()["id"]
    ids = []
    for t, p in [("normalize_keys", {}), ("tag_blacklist", {"tags": ["X"]}), ("pad_numbers", {"digits": "2"})]:
        r = client.post("/api/rules", json={"provider_id": pid, "type": t, "params": p})
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    assert client.post("/api/rules", json={"provider_id": pid, "type": "nope"}).status_code == 422
    bad = client.post("/api/rules", json={"provider_id": pid, "type": "pad_numbers", "params": {"digits": "5"}})
    assert bad.status_code == 422 and "digits" in bad.json()["detail"]
    assert client.post("/api/rules", json={"provider_id": 999, "type": "normalize_keys"}).status_code == 404
    r = client.put("/api/rules/order", json={"provider_id": pid, "ids": [ids[2], ids[0], ids[1]]})
    assert [x["id"] for x in r.json()] == [ids[2], ids[0], ids[1]]
    assert [x["id"] for x in providers_by_name(client)["P"]["rules"]] == [ids[2], ids[0], ids[1]]
    assert client.put("/api/rules/order", json={"provider_id": pid, "ids": [ids[0]]}).status_code == 422
    r = client.patch(f"/api/rules/{ids[1]}", json={"enabled": False, "params": {"tags": ["A", "B"]}})
    assert r.json()["enabled"] is False and r.json()["params"] == {"tags": ["A", "B"]}
    assert client.patch(f"/api/rules/{ids[2]}", json={"params": {"digits": "9"}}).status_code == 422
    assert client.delete(f"/api/rules/{ids[0]}").status_code == 204
    assert client.patch(f"/api/rules/{ids[0]}", json={"enabled": True}).status_code == 404
    # common pipeline
    before = len(client.get("/api/providers").json()["common"])
    c = client.post("/api/rules", json={"provider_id": None, "type": "tag_case", "params": {"mode": "lower"}}).json()
    assert c["pipeline"] == "common" and c["position"] == before
    common_ids = [r["id"] for r in client.get("/api/providers").json()["common"]]
    rev = list(reversed(common_ids))
    assert client.put("/api/rules/order", json={"provider_id": None, "ids": rev}).status_code == 200
    assert [r["id"] for r in client.get("/api/providers").json()["common"]] == rev


# ---------------------------------------------------------------- all tracks / template


def test_all_tracks_endpoint(client, store):
    assert client.get("/api/tracks").status_code == 404
    open_ws(client)
    data = client.get("/api/tracks").json()
    assert len(data["tracks"]) == 11 and len(data["albums"]) == 4
    t = data["tracks"][0]
    assert {"album_id", "album_name", "album_folder", "rel_path", "tags", "original_tags", "modified_keys"} <= set(t)
    assert t["album_folder"].endswith("Night Signals") and t["album_name"] == "Night Signals"
    assert [x["album_id"] for x in data["tracks"]] == sorted(x["album_id"] for x in data["tracks"])


DESIGN_TPL = "{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}"


def test_template_preview_after_pipeline(client, store):
    open_ws(client)
    night = albums_by_name(client)["Night Signals"]
    client.post("/api/albums/assign-provider", json={"use_suggestions": True})
    prev = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]]}).json()
    client.post("/api/pipeline/apply", json={"album_ids": [night["id"]], "token": prev["token"]})
    r = client.post("/api/template/preview", json={"template": DESIGN_TPL, "album_id": night["id"], "ext": "mp3"}).json()
    assert r["ok"] and r["warnings"] == []
    paths = [i["path"] for i in r["items"]]
    assert paths == [
        "Yuki Tanaka/[2026] Night Signals/Disc 1/01. Opening.mp3",
        "Yuki Tanaka/[2026] Night Signals/Disc 1/02. Harbor.mp3",
        "Yuki Tanaka/[2026] Night Signals/Disc 2/01. Return.mp3",
        "Yuki Tanaka/[2026] Night Signals/Disc 2/02. Fade.mp3",
    ]
    # single-disc album: no Disc segment
    hd = albums_by_name(client)["Aria Nova - Spectrum"]
    r = client.post("/api/template/preview", json={"template": DESIGN_TPL, "album_id": hd["id"]}).json()
    assert r["items"][0]["path"] == "Aria Nova/Spectrum/01. Prism (192kHz24bit).flac"


def test_template_preview_errors_warnings_and_limit(client, store):
    open_ws(client)
    r = client.post("/api/template/preview", json={"template": "{title"}).json()
    assert r["ok"] is False and r["error"]["position"] == 0 and "non chiusa" in r["error"]["message"]
    r = client.post("/api/template/preview", json={"template": "{nonexistent}/{title}", "limit": 3}).json()
    assert len(r["items"]) == 3 and r["warnings"] == ["Variabile sconosciuta: {nonexistent}"]
    r = client.post("/api/template/preview", json={"template": "{album}/{title}", "track_ids": [1]}).json()
    assert len(r["items"]) == 1
    # Qobuz tracks have no DATE: year empty reported per item
    r = client.post("/api/template/preview", json={"template": "{year}/{title}", "limit": 100}).json()
    assert any("year" in i["empty_vars"] for i in r["items"])


def test_template_preview_custom_replacements(client, store):
    open_ws(client)
    r = client.post(
        "/api/template/preview",
        json={"template": "{title}", "limit": 1, "replacements": {"(": "[", ")": "]"}},
    ).json()
    assert r["items"][0]["path"].endswith(".flac")


# ---------------------------------------------------------------- Consistency one-click fix


def test_consistency_warning_and_uniform_fix_is_one_undoable_changeset(client, store):
    open_ws(client)
    hd = albums_by_name(client)["Aria Nova - Spectrum"]
    tracks = tracks_of(client, hd["id"])
    r = client.post(
        "/api/tracks/edit",
        json={"items": [{"track_id": tracks[0]["id"], "ops": [{"op": "set", "key": "ALBUM", "values": ["spectrum "]}]}]},
    )
    assert r.status_code == 200, r.text
    alb = albums_by_name(client)["Aria Nova - Spectrum"]
    cons = [f for f in alb["findings"] if f["key"] == "consistency:ALBUM"]
    assert len(cons) == 1 and cons[0]["tier"] == "decision" and cons[0]["dismissible"]
    act = cons[0]["action"]
    assert (act["type"], act["endpoint"], act["params"]) == (
        "apply", f"/api/albums/{hd['id']}/uniform-tag", {"tag": "ALBUM", "values": ["Spectrum"]}
    )
    assert act["label"] == "Uniforma a «Spectrum»" and "alternatives" not in act
    assert "solo per maiuscole" in cons[0]["message"]
    seq_before = client.get("/api/workspace").json()["undo_label"]
    r = client.post(f"/api/albums/{hd['id']}/uniform-tag", json={"tag": "ALBUM", "values": ["Spectrum"]})
    assert r.status_code == 200, r.text
    assert r.json()["changeset"]["label"].startswith("Uniforma ALBUM")
    assert all(t["tags"]["ALBUM"] == ["Spectrum"] for t in tracks_of(client, hd["id"]))
    assert not [f for f in albums_by_name(client)["Aria Nova - Spectrum"]["findings"] if f["key"] == "consistency:ALBUM"]
    assert client.post("/api/workspace/undo").status_code == 200  # ONE undo restores only the fix
    assert tracks_of(client, hd["id"])[0]["tags"]["ALBUM"] == ["spectrum "]
    assert client.get("/api/workspace").json()["undo_label"] == seq_before
    assert client.post(f"/api/albums/{hd['id']}/uniform-tag", json={"tag": "bad=key", "values": ["x"]}).status_code == 400
    assert client.post("/api/albums/9999/uniform-tag", json={"tag": "ALBUM", "values": ["x"]}).status_code == 404


def test_test_regex_endpoint(client, store):
    open_ws(client)
    night = albums_by_name(client)["Night Signals"]
    rx = r"^(?P<disc>\d+)_(?P<track>\d+)_(?P<title>.+?)$"
    r = client.post("/api/pipeline/test-regex", json={"pattern": rx, "album_id": night["id"]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] and d["matched"] == d["total"] == 4
    first = d["items"][0]
    assert first["text"].startswith("1_01_") and first["groups"]["disc"] == "1"
    d = client.post("/api/pipeline/test-regex", json={"pattern": rx}).json()  # whole workspace
    assert d["total"] > 4 and d["matched"] == 4
    assert any(i["groups"] is None for i in d["items"])
    bad = client.post("/api/pipeline/test-regex", json={"pattern": "(("}).json()
    assert bad["ok"] is False and bad["error"]
    assert client.post("/api/pipeline/test-regex", json={"pattern": rx, "source": "x"}).json()["ok"] is False
    assert client.post("/api/pipeline/test-regex", json={"pattern": rx, "album_id": 9999}).status_code == 404
    folder = client.post("/api/pipeline/test-regex", json={"pattern": "^(?P<album>.+)$", "source": "folder", "album_id": night["id"]}).json()
    assert folder["items"][0]["groups"]["album"] == "Night Signals"


def test_rule_trace_shows_intermediate_changes_for_selected_tracks(client, store):
    open_ws(client)
    album = albums_by_name(client)["Aria Nova - Spectrum"]
    track_id = tracks_of(client, album["id"])[0]["id"]
    provider = client.post("/api/providers", json={"name": "Trace test", "use_common": False}).json()
    provider_id = provider["id"]
    rules = [
        ("tag_set", {"tag": "COMMENT", "value": "First"}, True),
        ("tag_set", {"tag": "COMMENT", "value": "Skipped"}, False),
        ("tag_set", {"tag": "COMMENT", "value": "Second", "mode": "overwrite"}, True),
        ("tag_blacklist", {"tags": ["COMMENT"]}, True),
    ]
    rule_ids = []
    for rule_type, params, enabled in rules:
        response = client.post("/api/rules", json={
            "provider_id": provider_id, "type": rule_type, "params": params, "enabled": enabled,
        })
        assert response.status_code == 201, response.text
        rule_ids.append(response.json()["id"])

    selection = {"track_ids": [track_id], "providers": {album["id"]: provider_id}}
    assert provider["use_common"] is False
    normal = client.post("/api/pipeline/preview", json=selection).json()
    traced = client.post("/api/pipeline/preview", json={**selection, "trace": True}).json()
    assert "rule_trace" not in normal["albums"][0]
    assert traced["token"] == normal["token"]
    assert traced["changed_tracks"] == normal["changed_tracks"] == 0
    trace = traced["albums"][0]["rule_trace"]
    assert [step["rule_id"] for step in trace] == [rule_ids[i] for i in [0, 2, 3]]
    assert [step["position"] for step in trace] == [1, 3, 4]
    assert all([track["track_id"] for track in step["tracks"]] == [track_id] for step in trace)
    changes = [step["tracks"][0]["tags"][0] for step in trace]
    assert [(change["kind"], change["old"], change["new"]) for change in changes] == [
        ("added", [], ["First"]),
        ("changed", ["First"], ["Second"]),
        ("removed", ["Second"], []),
    ]


def test_common_genre_alias_preview_apply_and_undo(client, store):
    open_ws(client)
    album_id = albums_by_name(client)["Night Signals"]["id"]
    track_id = tracks_of(client, album_id)[0]["id"]
    original = ["Hip Hop", "Pop/Rock"]
    assert client.post("/api/tracks/edit", json={"items": [
        {"track_id": track_id, "ops": [{"op": "set", "key": "GENRE", "values": original}]},
    ]}).status_code == 200
    rule = client.post("/api/rules", json={
        "provider_id": None, "type": "canonicalize_genres", "params": {"aliases": ["Hip Hop = Hip-Hop"]},
    }).json()
    assert rule["pipeline"] == "common"
    selection = {"album_ids": [album_id]}
    preview = client.post("/api/pipeline/preview", json={**selection, "trace": True}).json()
    step = next(s for s in preview["albums"][0]["rule_trace"] if s["rule_id"] == rule["id"])
    assert step["tracks"][0]["tags"][0]["new"] == ["Hip-Hop", "Pop/Rock"]
    assert tracks_of(client, album_id)[0]["tags"]["GENRE"] == original
    assert client.post("/api/pipeline/apply", json={**selection, "token": preview["token"]}).status_code == 200
    assert tracks_of(client, album_id)[0]["tags"]["GENRE"] == ["Hip-Hop", "Pop/Rock"]
    assert client.post("/api/workspace/undo").status_code == 200
    assert tracks_of(client, album_id)[0]["tags"]["GENRE"] == original
