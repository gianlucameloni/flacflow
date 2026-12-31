from __future__ import annotations

import copy
import os
import shutil
from pathlib import Path

import pytest
from conftest import jpeg_bytes, wait_loaded
from fastapi.testclient import TestClient

from flacflow.core import settings_io
from flacflow.main import create_app
from flacflow.settings import Settings


def open_ws(client: TestClient, path: str = "Acquisti") -> None:
    assert client.post("/api/workspace/open", json={"path": path}).status_code == 202
    assert wait_loaded(client)["status"] == "loaded"


def std(client: TestClient) -> dict:
    return next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")


def plan(client: TestClient, dests=("flac",), album_ids=None):
    return client.post(
        "/api/export/plan",
        json={"profile_id": std(client)["id"], "destinations": list(dests), "album_ids": album_ids},
    )


# ------------------------------------------------------------------ general settings


def test_general_defaults_and_validation(client: TestClient):
    g = client.get("/api/settings/general").json()
    assert "disc" in g["disc_regex"] and g["cover_names"][0] == "cover"
    assert "processed_dir" not in g
    assert client.put("/api/settings/general", json={"disc_regex": "(unclosed"}).status_code == 400
    r = client.put("/api/settings/general", json={"disc_regex": r"^\d+$"})
    assert r.status_code == 400 and "disc" in r.json()["detail"]
    assert client.put("/api/settings/general", json={"cover_names": []}).status_code == 400
    assert client.put("/api/settings/general", json={"cover_names": ["a/b"]}).status_code == 400
    r = client.put(
        "/api/settings/general",
        json={"cover_names": [" Front ", "cover", "front"], "processed_dir": "Done"},  # ignored
    )
    assert r.status_code == 200
    assert r.json()["cover_names"] == ["front", "cover"]
    assert "processed_dir" not in r.json()
    assert "processed_dir" not in client.get("/api/settings/export").json()


def test_intl_preference_roundtrips_with_settings(client: TestClient):
    general = "/api/settings/general"
    assert client.get(general).json()["intl_preference"] == "automatic"
    assert client.put(general, json={"intl_preference": "other"}).status_code == 400
    assert client.put(general, json={"intl_preference": "prefer_transliteration"}).json()["intl_preference"] == "prefer_transliteration"
    backup = client.get("/api/settings/file").json()
    assert backup["general"]["intl_preference"] == "prefer_transliteration"
    assert client.put(general, json={"intl_preference": "prefer_official"}).status_code == 200
    request = {"document": backup, "mode": "merge"}
    preview = client.post("/api/settings/file/preview", json=request).json()
    assert preview["valid"]
    assert {"key": "intl_preference", "old": "prefer_official", "new": "prefer_transliteration"} in preview["sections"]["general"]["changes"]
    assert client.post("/api/settings/file/import", json=request).status_code == 200
    assert client.get(general).json()["intl_preference"] == "prefer_transliteration"
    backup["general"]["intl_preference"] = "other"
    assert client.post("/api/settings/file/preview", json=request).json()["valid"] is False


def test_regex_live_test(client: TestClient):
    r = client.post(
        "/api/settings/general/test-regex",
        json={"disc_regex": r"^vol\.? ?(?P<disc>\d+)$", "names": ["Vol. 2", "CD1", "x"]},
    ).json()
    assert r["ok"] and [x["disc"] for x in r["results"]] == [2, None, None]
    bad = client.post(
        "/api/settings/general/test-regex", json={"disc_regex": r"\d+", "names": ["a"]}
    ).json()
    assert not bad["ok"] and "disc" in bad["error"]


def test_load_uses_db_disc_regex_and_cover_names(client: TestClient, settings: Settings, make_flac):
    root = settings.source / "Custom" / "Album"
    for disc in (1, 2):
        make_flac(root / f"Volume {disc}" / "01 a.flac", [("ARTIST", "A"), ("ALBUM", "X"), ("TITLE", "a")])
    (root / "scan.jpg").write_bytes(jpeg_bytes())
    open_ws(client, "Custom")
    assert len(client.get("/api/albums").json()) == 2  # default regex: "Volume 1" is not a disc
    client.delete("/api/workspace")
    client.put(
        "/api/settings/general",
        json={"disc_regex": r"^volume (?P<disc>\d+)$", "cover_names": ["scan"]},
    )
    open_ws(client, "Custom")
    albums = client.get("/api/albums").json()
    assert len(albums) == 1
    assert albums[0]["cover"] == "file"


# ------------------------------------------------------------------ settings file


def customise(c: TestClient) -> None:
    prov = c.post("/api/providers", json={"name": "Mio", "use_common": False}).json()
    r = c.post(
        "/api/rules",
        json={"provider_id": prov["id"], "type": "tag_set",
              "params": {"tag": "COMMENT", "value": "ciao", "mode": "overwrite"}},
    )
    assert r.status_code == 201, r.text
    c.put("/api/settings/export", json={"replacements": {"?": "_", "é": "e"}})
    enc = c.post("/api/encoder-profiles", json={"name": "ABR 192", "mode": "abr", "bitrate": 192}).json()
    c.post(
        "/api/export-profiles",
        json={"name": "Mini",
              "flac": {"template": "{album}/{track:02}. {title}", "intl_titles": "keep"},
              "mp3": {"template": "{artist}/{title}", "encoder_profile_id": enc["id"],
                      "cover_max_px": 600, "intl_titles": "compose_keep"},
              "opus": {"intl_titles": "intl_both"}, "flac_lite": {"intl_titles": "compose_both"}},
    )
    c.put("/api/settings/general", json={"cover_names": ["front"]})


def fresh_client(tmp_path: Path, settings: Settings) -> TestClient:
    # the first installation's roots stay allowed, so base paths in a document are valid here too
    s2 = Settings(source=settings.source, export_flac=tmp_path / "e2" / "f",
                  export_mp3=tmp_path / "e2" / "m", config=tmp_path / "config2",
                  export_roots=",".join(str(r) for r in (*settings.allowed_roots, tmp_path / "e2")))
    c = TestClient(create_app(s2))
    c.__enter__()
    return c


def test_roundtrip_identical(client: TestClient, tmp_path: Path, settings: Settings):
    customise(client)
    assert client.post("/api/rules", json={
        "type": "strip_patterns", "params": {"patterns": ["(Explicit)", "(Live)"],
                                            "pattern_tags": [["TITLE", "ALBUM"], ["TITLE"]]},
    }).status_code == 201
    path_rules = {"dots_only": "·", "strip_trailing_dots": False, "collapse_spaces": False}
    assert client.put("/api/settings/export", json=path_rules).status_code == 200
    doc = client.get("/api/settings/file")
    assert doc.headers["content-disposition"].startswith("attachment")
    d1 = doc.json()
    assert d1["format"] == "flacflow-settings" and d1["version"] == 1
    c2 = fresh_client(tmp_path, settings)
    try:
        pv = c2.post("/api/settings/file/preview", json={"document": d1, "mode": "replace"}).json()
        assert pv["valid"] and "Mio" in pv["sections"]["providers"]["added"]
        r = c2.post("/api/settings/file/import", json={"document": d1, "mode": "replace"})
        assert r.status_code == 200, r.text
        assert c2.get("/api/settings/file").json() == d1
        assert path_rules.items() <= c2.get("/api/settings/export").json().items()
        # the imported Mini profile resolves its encoder by name
        mini = next(p for p in c2.get("/api/export-profiles").json() if p["name"] == "Mini")
        encs = {e["id"]: e["name"] for e in c2.get("/api/encoder-profiles").json()}
        assert encs[mini["mp3"]["encoder_profile_id"]] == "ABR 192"
        assert mini["flac"]["intl_titles"] == "keep"
        assert mini["mp3"]["intl_titles"] == "compose_keep"
        assert mini["opus"]["intl_titles"] == "intl_both"
        assert mini["flac_lite"]["intl_titles"] == "compose_both"
        # importing it again changes nothing
        c2.post("/api/settings/file/import", json={"document": d1, "mode": "replace"})
        assert c2.get("/api/settings/file").json() == d1
    finally:
        c2.__exit__(None, None, None)


def broken(doc: dict, fn) -> dict:
    d = copy.deepcopy(doc)
    fn(d)
    return d


@pytest.mark.parametrize(
    "mutate, needle",
    [
        (lambda d: d.update(format="x"), "Formato"),
        (lambda d: d.update(version=2), "Versione"),
        (lambda d: d["common_rules"].append({"type": "nope", "params": {}}), "sconosciuto"),
        (lambda d: d["common_rules"].append({"type": "tag_set", "params": {"tag": 3}}), "common_rules[11]"),
        (lambda d: d["providers"][0]["hints"].update(path_regex="(("), "regex non valida"),
        (lambda d: d["providers"][0]["rules"].append(
            {"type": "tag_from_path", "params": {"pattern": "(("}}), "providers[0]"),
        (lambda d: d["export_profiles"][0]["flac"].update(template="{album"), "template"),
        (lambda d: d["export_profiles"][0]["mp3"].update(encoder_profile="Ghost"), "Ghost"),
        (lambda d: d["providers"].append(dict(d["providers"][0])), "duplicato"),
        (lambda d: d["general"].update(disc_regex=r"\d+"), "disc"),
        (lambda d: d["encoder_profiles"].__setitem__(0, {"name": "x", "mode": "cbr", "bitrate": 5}), "bitrate"),
        (lambda d: d.update(encoder_profiles=[]), "almeno un profilo encoder"),
        (lambda d: d.update(sanitize_replacements={"ab": "x"}), "un solo carattere"),
    ],
)
def test_invalid_documents_rejected(client: TestClient, mutate, needle):
    good = client.get("/api/settings/file").json()
    before = good
    bad = broken(good, mutate)
    pv = client.post("/api/settings/file/preview", json={"document": bad, "mode": "replace"}).json()
    assert pv["valid"] is False and any(needle in e for e in pv["errors"]), pv["errors"]
    r = client.post("/api/settings/file/import", json={"document": bad, "mode": "replace"})
    assert r.status_code == 422 and r.json()["detail"]["errors"]
    assert client.get("/api/settings/file").json() == before  # nothing changed


def test_non_object_documents(client: TestClient):
    for doc in (None, [], "x", {}):
        r = client.post("/api/settings/file/import", json={"document": doc, "mode": "merge"})
        assert r.status_code == 422


def test_merge_semantics(client: TestClient):
    cur = client.get("/api/settings/file").json()
    names = [p["name"] for p in cur["providers"]]
    doc = {
        "format": "flacflow-settings", "version": 1,
        "providers": [
            {"name": "Qobuz", "use_common": False, "hints": {}, "rules": [
                {"type": "tag_set", "params": {"tag": "COMMENT", "value": "q", "mode": "overwrite"}}]},
            {"name": "Nuovo", "rules": []},
        ],
        "common_rules": [],
        "sanitize_replacements": {"é": "e"},
        "export_profiles": [{"name": "Extra", "flac": {}, "mp3": {"encoder_profile": "CBR 320"}}],
    }
    pv = client.post("/api/settings/file/preview", json={"document": doc, "mode": "merge"}).json()
    assert pv["sections"]["providers"] == {"added": ["Nuovo"], "replaced": ["Qobuz"], "removed": [], "rules": 1}
    assert pv["sections"]["common"]["action"] == "kept"
    assert client.post("/api/settings/file/import", json={"document": doc, "mode": "merge"}).status_code == 200
    new = client.get("/api/settings/file").json()
    assert [p["name"] for p in new["providers"]] == [*names, "Nuovo"]
    q = next(p for p in new["providers"] if p["name"] == "Qobuz")
    assert q["use_common"] is False and len(q["rules"]) == 1
    assert new["common_rules"] == cur["common_rules"]  # empty list in merge mode = keep
    assert new["sanitize_replacements"]["é"] == "e" and "?" in new["sanitize_replacements"]  # union
    assert [p["name"] for p in new["export_profiles"]] == ["Standard", "Extra"]
    extra = new["export_profiles"][1]
    assert extra["mp3"]["encoder_profile"] == "CBR 320"
    assert all(extra[dest]["intl_titles"] == "compose" for dest in ("flac", "mp3", "opus", "flac_lite"))
    assert new["encoder_profiles"] == cur["encoder_profiles"]


def test_replace_unassigns_albums_of_removed_providers(client: TestClient, library: Path):
    open_ws(client)
    prov = {p["name"]: p["id"] for p in client.get("/api/providers").json()["providers"]}
    albums = client.get("/api/albums").json()
    for a in albums:
        client.post("/api/albums/assign-provider",
                    json={"provider_id": prov["Qobuz"], "album_ids": [a["id"]]})
    assert all(a["provider_id"] == prov["Qobuz"] for a in client.get("/api/albums").json())
    doc = client.get("/api/settings/file").json()
    doc["providers"] = [p for p in doc["providers"] if p["name"] != "Qobuz"]
    pv = client.post("/api/settings/file/preview", json={"document": doc, "mode": "replace"}).json()
    assert pv["sections"]["providers"]["removed"] == ["Qobuz"]
    assert pv["albums_losing_provider"] == len(albums)
    assert client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"}).status_code == 200
    assert all(a["provider_id"] is None for a in client.get("/api/albums").json())
    # kept providers keep their ids (albums assigned to them stay assigned)
    assert {p["name"] for p in client.get("/api/providers").json()["providers"]} == {
        p["name"] for p in doc["providers"]}


def test_import_is_atomic(client: TestClient, settings: Settings, monkeypatch):
    before = client.get("/api/settings/file").json()
    doc = copy.deepcopy(before)
    doc["providers"] = [{"name": "Solo", "rules": []}]
    doc["common_rules"] = []
    doc["general"]["disc_regex"] = r"^x(?P<disc>\d)"
    orig = settings_io._put

    def boom(session, key, value):
        orig(session, key, value)
        raise RuntimeError("disk full")

    monkeypatch.setattr(settings_io, "_put", boom)
    with pytest.raises(RuntimeError):
        client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"})
    monkeypatch.undo()
    assert client.get("/api/settings/file").json() == before


# ------------------------------------------------------------------ planner: split albums


def make_split_album(settings: Settings, make_flac) -> None:
    root = settings.source / "Split" / "Mix"
    for n in (1, 2, 3):
        tags = [("ALBUM", "Mix"), ("TITLE", f"t{n}"), ("TRACKNUMBER", str(n)), ("DATE", "2020")]
        tags += [("ARTIST", "Main")] if n != 3 else [("ARTIST", "Main"), ("ARTIST", "Guest")]
        make_flac(root / f"{n:02d} t.flac", tags)


def test_split_warning_and_fix(client: TestClient, settings: Settings, make_flac):
    make_split_album(settings, make_flac)
    open_ws(client, "Split")
    p = plan(client).json()
    assert p["ok"]  # warning only, never blocking
    assert len(p["splits"]) == 1
    sp = p["splits"][0]
    assert sp["destination"] == "flac" and len(sp["folders"]) == 2
    assert [c["title"] for c in sp["culprits"]] == ["t3"]
    assert sp["fixable"] and "ALBUMARTIST" in sp["hint"]
    r = client.post("/api/export/fix-albumartist", json={"album_id": sp["album_id"]})
    assert r.status_code == 200, r.text
    p2 = plan(client).json()
    assert p2["splits"] == [] and p2["ok"]
    # undoable
    client.post("/api/workspace/undo")
    assert len(plan(client).json()["splits"]) == 1


def test_no_split_for_regular_multidisc(client: TestClient, library: Path):
    open_ws(client)
    p = plan(client, ("flac", "mp3")).json()
    assert p["splits"] == []


def test_split_not_fixable_when_template_complex(client: TestClient, settings: Settings, make_flac):
    make_split_album(settings, make_flac)
    open_ws(client, "Split")
    prof = std(client)
    prof["flac"]["template"] = "{artist}/{album}/{track:02}. {title}"
    # {artist} only: still fixable? no - album artist is not part of this template
    client.put(f"/api/export-profiles/{prof['id']}", json=prof)
    sp = plan(client).json()["splits"][0]
    assert sp["fixable"]  # artist-only first segment is covered by the fix
    prof["flac"]["template"] = "{genre?{genre}}{artist}/{album}/{track:02}. {title}"
    client.put(f"/api/export-profiles/{prof['id']}", json=prof)
    sp = plan(client).json()["splits"][0]
    assert not sp["fixable"]


# ------------------------------------------------------------------ robustness


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_unwritable_export_root(client: TestClient, library: Path, settings: Settings):
    open_ws(client)
    settings.export_flac.mkdir(parents=True, exist_ok=True)  # created at startup
    settings.export_flac.chmod(0o555)
    try:
        p = plan(client).json()
    finally:
        settings.export_flac.chmod(0o755)
    assert not p["ok"] and any("non è scrivibile" in e for e in p["errors"])


def test_source_removed_between_load_and_plan(client: TestClient, library: Path, settings: Settings):
    open_ws(client)
    shutil.rmtree(settings.source / "Acquisti")
    p = plan(client)
    assert p.status_code == 200
    assert not p.json()["ok"]
    assert any("non è più disponibile" in e for it in p.json()["items"] for e in it["errors"])
    assert client.get("/api/albums").status_code == 200
    assert client.get("/api/workspace").status_code == 200
    assert client.delete("/api/workspace").status_code in (200, 204)


def test_file_removed_between_plan_and_run(client: TestClient, library: Path, settings: Settings):
    open_ws(client)
    p = plan(client).json()
    victim = settings.source / "Acquisti" / "Nested" / "Rina" / "Blue" / "01 a.flac"
    victim.unlink()
    r = client.post("/api/export/runs", json={
        "profile_id": std(client)["id"], "destinations": ["flac"], "token": p["token"]})
    assert r.status_code == 409  # state changed -> regenerate the preview
    p2 = plan(client).json()
    assert not p2["ok"]


# ------------------------------------------------------------------ album fields of the Edit panel (DESIGN 18.12)


def test_album_fields_setting(client: TestClient):
    g = client.get("/api/settings/general").json()
    default = ["ALBUM", "ALBUMARTIST", "DATE", "GENRE", "ORIGINALDATE", "DISCTOTAL", "LABEL", "COMPILATION"]
    assert g["album_fields"] == default == g["default_album_fields"]
    # validation: a list of tag names (printable ASCII, no '=')
    for bad in ("ALBUM", ["A=B"], [1], ["ÀLBUM"]):
        assert client.put("/api/settings/general", json={"album_fields": bad}).status_code in (400, 422), bad
    assert client.get("/api/settings/general").json()["album_fields"] == default
    # stored in order, trimmed, upper-cased, de-duplicated, blanks dropped
    r = client.put("/api/settings/general", json={"album_fields": [" date ", "Album", "DATE", "", "MYTAG"]})
    assert r.status_code == 200 and r.json()["album_fields"] == ["DATE", "ALBUM", "MYTAG"]
    # an empty list is a choice
    assert client.put("/api/settings/general", json={"album_fields": []}).json()["album_fields"] == []
    client.put("/api/settings/general", json={"album_fields": ["GENRE", "DATE"]})
    # export / import
    doc = client.get("/api/settings/file").json()
    assert doc["general"]["album_fields"] == ["GENRE", "DATE"]
    del doc["general"]["tag_schema"]["album"]  # an older document: only album_fields
    doc["general"]["album_fields"] = ["LABEL", "ALBUM"]
    r = client.post("/api/settings/file/import", json={"document": doc, "mode": "merge"})
    assert r.status_code == 200, r.text
    assert client.get("/api/settings/general").json()["album_fields"] == ["LABEL", "ALBUM"]
    doc["general"]["album_fields"] = ["A=B"]
    assert client.post("/api/settings/file/preview", json={"document": doc, "mode": "merge"}).json()["valid"] is False


def test_duration_percent_round_trip(client: TestClient):
    url = "/api/settings/general"
    key = "edition_duration_percent"
    assert client.get(url).json()[key] == 5
    for invalid in (-1, 101, True, "5"):
        assert client.put(url, json={key: invalid}).status_code in (400, 422)
    assert client.put(url, json={key: 2.5}).json()[key] == 2.5
    document = client.get("/api/settings/file").json()
    assert document["general"][key] == 2.5
    assert client.put(url, json={key: 0}).json()[key] == 0
    payload = {"document": document, "mode": "merge"}
    assert client.post("/api/settings/file/import", json=payload).status_code == 200
    assert client.get(url).json()[key] == 2.5
    document["general"][key] = -1
    assert not client.post("/api/settings/file/preview", json=payload).json()["valid"]


def test_audio_limit_at_startup(settings: Settings):
    url = "/api/settings/general"
    with TestClient(create_app(settings)) as client:
        for bad in (0, 33, True, 2.5, "4"):
            assert client.put(url, json={"max_encoders": bad}).status_code == 422
        result = client.put(url, json={"max_encoders": 6}).json()
        assert result["audio_cpus"] >= 1
        assert result["max_encoders"] == 6 and result["active_encoders"] == 2

    with TestClient(create_app(settings)) as client:
        result = client.get(url).json()
        assert result["active_encoders"] == 6 and not result["encoders_managed"]
        assert client.app.state.exporter.settings.max_encoders == 6
        assert client.app.state.exporter.gate.limit == 6

    with TestClient(create_app(settings.model_copy(update={"max_encoders": 4}))) as client:
        result = client.put(url, json={"max_encoders": 8}).json()
        assert result["encoders_managed"] and result["active_encoders"] == 4
        assert result["max_encoders"] == 6


def test_market_settings_round_trip(client: TestClient):
    url = "/api/settings/general"
    key = "edition_markets"
    assert client.get(url).json()[key] == {}
    for bad in ({"strict": ["JP"]}, {"invalid": []}, {"global": ["US", "US"]}, {"itunes": ["XX"]}, {"global": ["JP"] * 7}):
        assert client.put(url, json={key: bad}).status_code in (400, 422)
    config = {"global": ["US", "JP"], "discogs": ["IT"], "itunes": [], "strict": True}
    assert client.put(url, json={key: config}).json()[key] == config
    document = client.get("/api/settings/file").json()
    assert document["general"][key] == config
    assert client.put(url, json={key: {}}).json()[key] == {}
    payload = {"document": document, "mode": "merge"}
    assert client.post("/api/settings/file/import", json=payload).status_code == 200
    assert client.get(url).json()[key] == config
    document["general"][key] = {"global": ["XX"]}
    assert not client.post("/api/settings/file/preview", json=payload).json()["valid"]


def test_edition_suffix_round_trip(client: TestClient):
    url = "/api/settings/general"
    key = "edition_suffixes"
    for invalid in (["2025"], ["[Bonus]"], ["a\nb"], ["a" * 81], ["a"] * 101):
        assert client.put(url, json={key: invalid}).status_code in (400, 422)
    assert client.put(url, json={key: [" Archive Mix ", "archive mix"]}).json()[key] == ["Archive Mix"]
    document = client.get("/api/settings/file").json()
    assert document["general"][key] == ["Archive Mix"]
    assert client.put(url, json={key: []}).json()[key] == []
    assert client.post("/api/settings/file/import", json={"document": document, "mode": "merge"}).is_success
    assert client.get(url).json()[key] == ["Archive Mix"]
