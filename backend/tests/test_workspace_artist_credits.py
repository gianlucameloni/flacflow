from sqlmodel import Session
from test_export import open_ws

from flacflow.core import artist_credits
from flacflow.core import tags as T
from flacflow.core.intl_compose import compose_tags
from flacflow.db.models import Track

URL = "/api/workspace/artist-credits"


def _edit(client, track_id, **tags):
    response = client.post("/api/tracks/edit", json={
        "items": [{"track_id": track_id, "ops": [
            {"op": "set", "key": key, "values": values} for key, values in tags.items()
        ]}],
    })
    assert response.status_code == 200, response.text


def _track_id(client, album_id, index=0):
    return client.get(f"/api/albums/{album_id}/tracks").json()["tracks"][index]["id"]


def _credits(client):
    review = client.get(URL)
    assert review.status_code == 200, review.text
    data = review.json()
    return data, {credit["original"]: credit for credit in data["pending"]}


def _layout(client, tid, base, original):
    with Session(client.app.state.engine) as session:
        return artist_credits.layouts(session.get(Track, tid).current_tags, base).get(original)


def _save(client, review, row, separators):
    return client.post(URL, json={
        "workspace_id": review["workspace_id"], "original": row["original"],
        "token": row["token"], "separators": separators,
    })


def test_workspace_artist_credit_review_preserves_existing_credit_formats(client, library):
    open_ws(client)
    albums = {album["name"]: album["id"] for album in client.get("/api/albums").json()}
    name = "Marta, Inc. feat. Jules"
    keep = "Earth, Wind & Fire"
    first = _track_id(client, albums["Night"])
    second = _track_id(client, albums["Live"])
    structured = _track_id(client, albums["Night"], 1)
    band = _track_id(client, albums["Blue"])
    translated = "Marta International, Inc. feat. Jules"
    _edit(client, first, ARTIST=[name], ARTIST_INTL=[translated], ARTISTS=["Different", "Names"])
    _edit(client, second, ALBUMARTIST=[name], ALBUMARTIST_INTL=["A whole-credit translation"])
    _edit(client, structured, ARTIST=[name], ARTISTS=["Marta, Inc.", "Jules"])
    _edit(client, band, ARTIST=[keep], ALBUMARTIST=["Tori", "Izzy"])

    data, rows = _credits(client)
    assert {albums["Night"], albums["Blue"]} <= set(data["multiple_album_ids"])
    assert albums["Live"] not in data["multiple_album_ids"]
    row = rows[name]
    assert row["fields"] == ["ALBUMARTIST", "ARTIST"]
    assert {track["id"] for track in row["tracks"]} == {first, second}
    assert row["parts"] == ["Marta", ", ", "Inc.", " feat. ", "Jules"]
    assert row["existing_lists"] == [{"field": "ARTISTS", "names": ["Different", "Names"]}]
    assert _save(client, data, row, [2]).status_code == 422

    response = _save(client, data, row, [3])
    assert response.status_code == 200, response.text
    assert response.json()["tracks_changed"] == 2
    assert _layout(client, first, "ARTIST", name).international == ["Marta International, Inc.", ""]
    assert _layout(client, second, "ALBUMARTIST", name).international == ["", ""]
    assert _layout(client, structured, "ARTIST", name) is None
    tracks = {track["id"]: track for track in client.get("/api/tracks").json()["tracks"]}
    assert T.get_values(tracks[first]["tags"], "ARTIST") == [name]
    assert T.get_values(tracks[first]["tags"], "ARTIST_INTL") == [translated]
    assert T.get_values(tracks[first]["tags"], "ARTISTS") == ["Different", "Names"]
    assert T.get_values(tracks[second]["tags"], "ALBUMARTIST_INTL") == ["A whole-credit translation"]
    assert T.get_values(tracks[structured]["tags"], "ARTISTS") == ["Marta, Inc.", "Jules"]
    assert _save(client, data, row, [3]).status_code == 409
    assert client.post("/api/workspace/undo").status_code == 200
    assert name in _credits(client)[1]
    assert _layout(client, second, "ALBUMARTIST", name) is None
    assert client.post("/api/workspace/redo").status_code == 200

    data, rows = _credits(client)
    assert name not in rows
    assert albums["Live"] in data["multiple_album_ids"]
    response = _save(client, data, rows[keep], [])
    assert response.status_code == 200, response.text
    assert _layout(client, band, "ARTIST", keep).separators == []
    assert keep not in _credits(client)[1]


def test_workspace_artist_credit_rejects_stale_membership_and_translation(client, library):
    open_ws(client)
    name = "Avery & Jules"
    album = next(a["id"] for a in client.get("/api/albums").json() if a["name"] == "Night")
    first = _track_id(client, album)
    second = _track_id(client, album, 1)
    _edit(client, first, ARTIST=[name])
    data, rows = _credits(client)
    _edit(client, first, ARTIST_INTL=["Avery and Jules"])
    response = _save(client, data, rows[name], [1])
    assert response.status_code == 409
    assert response.json(raw=True)["detail"]["code"] == "artist_credit.changed"
    data, rows = _credits(client)
    _edit(client, second, ARTIST=[name])
    assert _save(client, data, rows[name], [1]).status_code == 409
    assert _layout(client, first, "ARTIST", name) is None
    data, rows = _credits(client)
    assert _save(client, {**data, "workspace_id": data["workspace_id"] + 1}, rows[name], [1]).status_code == 409
    assert _save(client, data, rows[name], [1]).status_code == 200


def test_intl_edits_preserve_a_decision_until_the_user_chooses_a_different_layout(client, library):
    open_ws(client)
    original = "Avery & Jules"
    album = client.get("/api/albums").json()[0]["id"]
    tid = _track_id(client, album)
    _edit(client, tid, ARTIST=[original])
    data, rows = _credits(client)
    assert _save(client, data, rows[original], [1]).status_code == 200

    url = f"/api/albums/{album}/intl-titles/apply"
    edit = {"tag": "ARTIST", "original": original, "track_ids": [tid]}
    response = client.post(url, json={"edits": [{**edit, "value": "Avery with Jules"}]})
    assert response.status_code == 200, response.text
    credit = _layout(client, tid, "ARTIST", original)
    assert credit.separators == [1]
    assert credit.international == ["", ""]
    assert original not in _credits(client)[1]
    with Session(client.app.state.engine) as session:
        tags = session.get(Track, tid).current_tags
        assert T.get_values(compose_tags(tags, "compose"), "ARTIST") == ["Avery & Jules (Avery with Jules)"]

    def flac_projection():
        preview = client.post(f"/api/albums/{album}/intl-titles/export-preview", json={
            "tag": "ARTIST", "track_ids": [tid],
        })
        assert preview.status_code == 200, preview.text
        flac = next(row for row in preview.json()["destinations"] if row["format"] == "flac")
        return flac["outputs"][0]["tags"]

    assert flac_projection()["ARTISTS"] == ["Avery", "Jules"]
    response = client.post(url, json={"edits": [{**edit, "credit_separators": [], "value": [""]}]})
    assert response.status_code == 200, response.text
    assert _layout(client, tid, "ARTIST", original).separators == []
    assert original not in _credits(client)[1]
    with Session(client.app.state.engine) as session:
        tags = session.get(Track, tid).current_tags
        assert T.get_values(compose_tags(tags, "compose"), "ARTIST") == [original]
    assert "ARTISTS" not in flac_projection()
