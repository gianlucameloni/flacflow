from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from flacflow.main import create_app

URL = "/api/settings/eq-presets"


def preset(name="Bass", preamp=-4, **options):
    return {"name": name, "preampDb": preamp, "bands": [{"type": "lowshelf", "frequency": 120, "gain": 3, "q": 0.8}], **options}


def save(client, presets):
    current = client.get(URL).json()
    r = client.put(URL, json={"revision": current["revision"], "presets": presets})
    assert r.status_code == 200, r.text
    return r.json()


def file(presets, **sections):
    return {"format": "flacflow-settings", "version": 1, "eq_presets": presets, **sections}


def preview(client, document, mode="replace"):
    return client.post("/api/settings/file/preview", json={"document": document, "mode": mode}).json(raw=True)


def apply(client, document, mode="replace"):
    return client.post("/api/settings/file/import", json={"document": document, "mode": mode})


def test_save_normalizes_names_and_rejects_stale_revisions(client, settings):
    before = client.get(URL).json()
    assert before["presets"] == []
    updated = save(client, [preset("  Bass  ")])
    assert updated["presets"] == [preset()]
    assert updated["revision"] != before["revision"]
    assert save(client, [preset()]) == updated
    r = client.put(URL, json={**before, "presets": [preset("Treble")]})
    assert r.status_code == 409 and r.json(raw=True)["detail"]["code"] == "eq_presets.changed"
    with TestClient(create_app(settings)) as other:
        assert other.get(URL).json() == updated
        deleted = save(other, [])
        assert deleted["presets"] == [] and deleted["revision"] not in (before["revision"], updated["revision"])
    assert client.put(URL, json=before).status_code == 409


def test_simultaneous_saves_only_commit_one_revision(client):
    revision = client.get(URL).json()["revision"]

    def write(name):
        return client.put(URL, json={"revision": revision, "presets": [preset(name)]})

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(write, ("Bass", "Treble")))
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert client.get(URL).json() == next(r.json() for r in responses if r.status_code == 200)


@pytest.mark.parametrize("presets", [
    [preset(" ")], [preset("a" * 81)], [preset("Straße"), preset("STRASSE")],
    [preset(str(i)) for i in range(101)], [preset(bands=[preset()["bands"][0]] * 13)],
    [preset(preamp=-36.01)], [preset(preamp=12.01)], [preset(preamp="-4")], [preset(preamp=True)],
    [preset(enabled=True)], [preset(volume=0.8)], [preset(bands=[{"type": "notch", "frequency": 20, "gain": 0, "q": 1}])],
    [preset(bands=[{"type": "peaking", "frequency": 19, "gain": 0, "q": 1}])],
    [preset(bands=[{"type": "peaking", "frequency": 100, "gain": -18.01, "q": 1}])],
    [preset(bands=[{"type": "highshelf", "frequency": 100, "gain": 0, "q": 0.09}])],
    None,
])
def test_invalid_shapes_never_reach_the_store(client, presets):
    before = save(client, [preset()])
    route = client.put(URL, json={"presets": presets, "revision": before["revision"]})
    assert route.status_code == 422, route.text
    document = file(presets, general={"cover_names": ["front"]})
    assert preview(client, document)["valid"] is False
    assert apply(client, document).status_code == 422
    assert client.get(URL).json() == before
    assert "cover" in client.get("/api/settings/general").json()["cover_names"]


@pytest.mark.parametrize("n", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_numbers_return_a_validation_response(client, n):
    before = client.get(URL).json()
    headers = {"content-type": "application/json"}
    r = client.put(URL, headers=headers, content=json.dumps({**before, "presets": [preset(preamp=n)]}))
    assert r.status_code == 422, r.text
    r = client.post("/api/settings/file/preview", headers=headers, content=json.dumps({"document": file([preset(preamp=n)])}))
    assert r.status_code == 200 and not r.json()["valid"]


def test_import_reports_casefold_merge_and_replace_and_rotates_revision(client):
    before = save(client, [preset("Retained"), preset("Bass")])
    document = file([preset("BASS", -8), preset("New", -2)])
    merge = preview(client, document, "merge")
    assert merge["valid"] and merge["sections"]["eq_presets"] == {
        "added": ["New"], "replaced": ["BASS"], "removed": [],
    }
    replace = preview(client, document)
    assert replace["valid"] and replace["sections"]["eq_presets"]["removed"] == ["Retained"]
    assert apply(client, document, "merge").status_code == 200
    merged = client.get(URL).json()
    assert merged["presets"] == [preset("Retained"), *document["eq_presets"]]
    assert merged["revision"] != before["revision"]
    assert client.put(URL, json=before).status_code == 409
    assert apply(client, document, "merge").status_code == 200
    assert client.get(URL).json() == merged
    assert apply(client, document).status_code == 200
    restored = client.get(URL).json()
    assert restored["presets"] == document["eq_presets"] and restored["revision"] != merged["revision"]
    exported = client.get("/api/settings/file").json()
    assert exported["version"] == 1 and exported["eq_presets"] == document["eq_presets"]
    assert "revision" not in exported and all(set(p) == {"name", "preampDb", "bands"} for p in exported["eq_presets"])


def test_missing_or_empty_presets_in_older_or_partial_imports(client):
    saved = save(client, [preset()])
    legacy = {"format": "flacflow-settings", "version": 1, "general": {"cover_names": ["front"]}}
    assert "eq_presets" not in preview(client, legacy)["sections"]
    assert apply(client, legacy).status_code == 200 and client.get(URL).json() == saved
    assert apply(client, legacy, "merge").status_code == 200 and client.get(URL).json() == saved
    assert apply(client, file([]), "merge").status_code == 200 and client.get(URL).json() == saved
    assert preview(client, file([]))["sections"]["eq_presets"]["removed"] == ["Bass"]
    assert apply(client, file([])).status_code == 200 and client.get(URL).json()["presets"] == []


def test_merge_cannot_exceed_the_saved_preset_limit(client):
    saved = save(client, [preset(str(i)) for i in range(100)])
    too_many = file([preset("Extra")])
    assert preview(client, too_many, "merge")["errors"][0]["code"] == "eq_presets.merge_limit"
    assert apply(client, too_many, "merge").status_code == 422
    assert client.get(URL).json() == saved


def test_put_requires_the_current_revision(client):
    assert client.put(URL, json={"presets": [preset()]}).status_code == 422
