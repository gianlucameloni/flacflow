"""Cross-layer review regressions using real overlay, migrations, adapters and offline fixtures."""
from io import BytesIO

import pytest
import test_online_fill
from PIL import Image
from sqlmodel import Session, select
from test_intl_titles import _quiet_network, tags_of, use  # noqa: F401
from test_online_fill import MB_REF, by_tag, edit, english, mb_night

from flacflow.core import cover_search
from flacflow.db.models import AlbumRelease, Changeset, Track


@pytest.fixture
def night_album(client, library):
    test_online_fill.open_ws(client)
    return test_online_fill.album_id(client, "Night")


@pytest.fixture
def draft(client, night_album, monkeypatch):
    night = night_album
    ids = list(english(client, night).values())
    use(monkeypatch, mb_night())
    url = f"/api/albums/{night}"
    lookup = client.get(url + "/online-fill", params={"release": MB_REF}).json(raw=True)
    assert lookup["saved_release"] is None
    return url + "/metadata-review", {
        "revision": lookup["review_revision"], "save_identity": True, "release": MB_REF,
        "edits": [by_tag(lookup)["LABEL"]],
        "intl_edits": [{"tag": "TITLE", "track_ids": [ids[0]], "value": "A new name"}],
    }, ids


def reference(client):
    with Session(client.app.state.engine) as s:
        return s.exec(select(AlbumRelease.release)).first()


def test_identity_without_track_edits_replays_and_branches(client, draft):
    url, body, ids = draft
    body.update(edits=[], intl_edits=[])
    response = client.post(url + "/apply", json=body)
    assert response.status_code == 200, response.text
    assert reference(client) == MB_REF
    assert client.post(url + "/apply", json=body).json()["changeset"] == response.json()["changeset"]
    assert client.post("/api/workspace/undo").is_success and reference(client) is None
    assert client.post("/api/workspace/redo").is_success and reference(client) == MB_REF
    client.post("/api/workspace/undo")
    edit(client, ids[0], [{"op": "set", "key": "GENRE", "values": ["Rock"]}])
    assert client.post(url + "/apply", json=body).status_code == 409
    assert reference(client) is None


def test_atomic_artwork_names_and_tags(client, draft, monkeypatch):
    url, body, ids = draft
    buf = BytesIO()
    Image.new("RGB", (240, 240), "blue").save(buf, "PNG")
    calls = []

    def download(*args):
        calls.append(True)
        return buf.getvalue()

    body["cover"] = {"provider": "caa", "full_url": "https://coverartarchive.org/unused"}
    monkeypatch.setattr(cover_search, "download", download)
    preview = client.post(url + "/preview", json=body)
    assert preview.status_code == 200, preview.text
    assert {r["tag"] for r in preview.json()["rows"]} >= {"LABEL", "TITLE_INTL"}
    assert reference(client) is None and not calls
    with Session(client.app.state.engine) as s:
        before = s.get(Track, ids[0]).current_pictures
    applied = client.post(url + "/apply", json=body)
    assert applied.status_code == 200, applied.text
    assert reference(client) == MB_REF
    assert tags_of(client, ids[0])["TITLE_INTL"] == ["A new name"]
    assert all(tags_of(client, i)["LABEL"] == ["Moon Records"] for i in ids)
    with Session(client.app.state.engine) as s:
        assert s.get(Track, ids[0]).current_pictures != before
        assert s.exec(select(Changeset).order_by(Changeset.seq.desc())).first().review["edits"][0]["release"] == MB_REF
    assert client.post("/api/workspace/undo").is_success
    assert reference(client) is None and "LABEL" not in tags_of(client, ids[-1])
    with Session(client.app.state.engine) as s:
        assert s.get(Track, ids[0]).current_pictures == before
    assert client.post("/api/workspace/redo").is_success
    assert reference(client) == MB_REF and len(calls) == 1


def test_tampering_and_concurrent_edit_fail_closed(client, draft):
    url, body, ids = draft
    forged = dict(body, edits=[dict(body["edits"][0], value="From another edition")])
    assert client.post(url + "/apply", json=forged).status_code == 409
    edit(client, ids[-1], [{"op": "set", "key": "GENRE", "values": ["New"]}])
    assert client.post(url + "/apply", json=body).status_code == 409
    assert "LABEL" not in tags_of(client, ids[0]) and reference(client) is None


def test_merge_suspends_and_undo_restores_reference(client, draft, night_album):
    night = night_album
    url, body, _ = draft
    assert client.post(url + "/apply", json=body).is_success
    other = next(a["id"] for a in client.get("/api/albums").json() if a["id"] != night)
    assert client.post("/api/albums/merge", json={"album_ids": [other], "target_id": night}).is_success
    assert reference(client) is None
    assert client.post("/api/workspace/undo").is_success
    assert reference(client) == MB_REF


def test_same_value_keeps_both_editions_distinct(client, draft):
    url, body, _ = draft
    field = body["edits"][0]
    other = {**field, "release": "discogs:42"}
    client.app.state.review_offers.remember(body["revision"], {"release_candidates": [], "fields": [other]})
    assert client.post(url + "/preview", json={**body, "edits": [other]}).status_code == 409
    assert client.post(url + "/preview", json=body).is_success
    assert client.post(url + "/apply", json=body).is_success
