"""Online fill of missing tags (DESIGN 18.19): proposed fields, edition gating, barcode first, the picked release, apply.

No real network: the helpers of ``test_intl_titles`` replace the HTTP layer; the answers are written by hand in the
shape of the documented MusicBrainz and Discogs APIs.
"""

from __future__ import annotations

import urllib.error
from typing import Any
from urllib.parse import urlsplit

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlmodel import Session, select
from test_cleanup import album_id, open_ws
from test_intl_titles import (  # noqa: F401 - _quiet_network is an autouse fixture
    _q,
    _quiet_network,
    tags_of,
    tids,
    use,
)

from flacflow.core import online_fill as of
from flacflow.core import tag_formats
from flacflow.core import tags as T
from flacflow.core.findings import missing_tag_action
from flacflow.db.models import AlbumRelease, Workspace
from flacflow.db.session import alembic_config, make_engine, run_migrations

MB_ID = "11111111-1111-4111-8111-111111111111"
MB_REF = f"musicbrainz:{MB_ID}"
DISCOGS_REF = "discogs:77"
RG_ID = "22222222-2222-4222-8222-222222222222"
ARTIST_ID = "33333333-3333-4333-8333-333333333333"
BARCODE = "4006381333931"  # a valid EAN-13


def configure_discogs(client: TestClient) -> None:
    assert client.put("/api/settings/general", json={"discogs_token": "test-token"}).status_code == 200


def discogs_night(date: str = "2020-05-01", count: int = 4, genre: str = "Pop"):
    year = int(date[:4])
    rec = {
        "title": "Night", "artists": [{"name": "Yuki"}], "country": "US",
        "year": year, "released": date, "genres": [genre],
        "tracklist": [{"position": str(i), "title": f"Track {i}"} for i in range(1, count + 1)],
        "labels": [{"name": "Night Label", "catno": "DG-1"}],
    }

    def route(url: str) -> Any:
        u = urlsplit(url)
        if u.netloc != "api.discogs.com":
            return None
        if u.path == "/database/search":
            query = _q(url)
            matched = query.get("release_title") == "Night" or "Night" in query.get("q", "")
            return {"results": [{"id": 77, "year": year}] if matched else []}
        if u.path == "/releases/77":
            return rec
        return None

    return route


def mb_night(date: str = "2020-05-01", count: int = 4, first: str = "2019-12-24", barcode: str = BARCODE, various: bool = False):
    name = "Various Artists" if various else "Yuki"
    credit = [{"name": name, "joinphrase": "", "artist": {"id": ARTIST_ID, "name": name}}]
    label = [{"catalog-number": "ABC-1", "label": {"name": "Moon Records"}}]
    hit = {"id": MB_ID, "title": "Night", "date": date, "track-count": count, "barcode": barcode,
           "artist-credit": credit, "label-info": label}

    def route(url: str) -> Any:
        u = urlsplit(url)
        if u.netloc != "musicbrainz.org":
            return None
        if u.path.endswith("/artist"):
            return {"artists": []}
        if u.path.endswith("/release"):
            query = _q(url)["query"]
            matched = query == f"barcode:{barcode}" or 'release:"Night"' in query
            return {"releases": [hit] if matched else []}
        if u.path.endswith("/release/" + MB_ID):
            return {**hit, "release-group": {"id": RG_ID, "first-release-date": first}}
        return None

    return route


def edit(client: TestClient, tid: int, ops: list[dict[str, Any]]) -> None:
    assert client.post("/api/tracks/edit", json={"items": [{"track_id": tid, "ops": ops}]}).status_code == 200


def english(client: TestClient, aid: int, date: str | None = None, barcode: str | None = None) -> dict[str, int]:
    """'Night' by 'Yuki', Latin names, no DATE (unless given), and none of the tags the fill proposes."""
    ids = tids(client, aid)
    for tid in ids.values():
        ops = [{"op": "set", "key": "ARTIST", "values": ["Yuki"]}, {"op": "set", "key": "ALBUM", "values": ["Night"]}]
        ops.append({"op": "set", "key": "DATE", "values": [date]} if date else {"op": "remove", "key": "DATE"})
        ops.append({"op": "set", "key": "BARCODE", "values": [barcode]} if barcode else {"op": "remove", "key": "BARCODE"})
        ops += [{"op": "remove", "key": k} for k in ("ALBUMARTIST", "GENRE", "LABEL", "ORIGINALDATE", "CATALOGNUMBER", "COMPILATION")]
        edit(client, tid, ops)
    return ids


def lookup(client: TestClient, aid: int, **params: str) -> dict[str, Any]:
    request = client.post if params.get("release") else client.get
    r = request(f"/api/albums/{aid}/online-fill", params=params)
    assert r.status_code == 200, r.text
    return r.json(raw=True)


def by_tag(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {f["tag"]: f for f in body["fields"]}


def set_schema(client: TestClient, required: list[str], recommended: list[str]) -> None:
    r = client.put("/api/settings/general", json={"tag_schema": {"required": required, "recommended": recommended}})
    assert r.status_code == 200, r.text


EXTENDED = ["GENRE", "ORIGINALDATE", "LABEL", "CATALOGNUMBER", "BARCODE", "COMPILATION",
            "MUSICBRAINZ_ALBUMID", "MUSICBRAINZ_RELEASEGROUPID", "MUSICBRAINZ_ALBUMARTISTID"]


@pytest.fixture
def night(client, library):
    open_ws(client)
    return album_id(client, "Night")


# ------------------------------------------------------------------ formats


def test_canonical_by_tag_and_precision():
    c = tag_formats.canonical
    assert c("DATE", "2020-05-01T07:00:00Z", "year") == "2020"
    assert c("DATE", "2020-05-01", "full") == "2020-05-01" and c("DATE", "2020-05", "full") is None
    assert c("DATE", "2020-05", "keep") == "2020-05" and c("DATE", "soon", "keep") is None
    assert c("ORIGINALDATE", "2019-12-24", "year") == "2019-12-24"  # always allows the full date
    assert c("BARCODE", "4006 3813 33931") == BARCODE and c("BARCODE", "123") is None
    assert c("COMPILATION", "true") == "1" and c("MUSICBRAINZ_ALBUMID", "{" + MB_ID.upper() + "}") == MB_ID
    assert c("GENRE", "  Pop ") == "Pop" and c("GENRE", "  ") is None


# ------------------------------------------------------------------ proposed fields


def test_proposed_fields_are_in_the_schema_missing_and_ticked_by_confidence(client, night, monkeypatch):
    ids = english(client, night)
    configure_discogs(client)
    net = use(monkeypatch, mb_night(), discogs_night())
    body = lookup(client, night)
    assert set(body) == {"edition_markets", "release_candidates", "chosen", "confirmed", "by_barcode", "barcode", "fields", "differs", "errors", "sources", "asked", "review_revision", "saved_release", "observed_tracks", "declared_tracks", "unavailable_release"}
    assert body["chosen"] == MB_REF and body["confirmed"] is True and body["by_barcode"] is False
    assert body["asked"] == ["MusicBrainz", "Discogs"] and body["errors"] == []
    f = by_tag(body)
    # the default schema: ALBUMARTIST DATE (required), GENRE ORIGINALDATE LABEL (recommended); nothing else is offered
    assert list(f) == ["ORIGINALDATE", "DATE", "ALBUMARTIST", "LABEL", "GENRE"]
    assert (f["ORIGINALDATE"]["value"], f["ORIGINALDATE"]["source"], f["ORIGINALDATE"]["level"]) == ("2019-12-24", "musicbrainz", "group")
    assert (f["DATE"]["value"], f["DATE"]["source"]) == ("2020", "musicbrainz")  # canonical under the "year" precision
    assert (f["ALBUMARTIST"]["value"], f["LABEL"]["value"], f["LABEL"]["source"]) == ("Yuki", "Moon Records", "musicbrainz")
    assert (f["GENRE"]["value"], f["GENRE"]["source"], f["GENRE"]["level"]) == ("Pop", "discogs", "hint")
    assert [x["ticked"] for x in body["fields"]] == [True, True, True, True, False]  # a genre is never pre-ticked
    assert all(x["track_ids"] == sorted(ids.values()) and x["scope"] == "album" and x["current"] == [] for x in body["fields"])
    assert {urlsplit(url).netloc for url in net.calls} == {"musicbrainz.org", "api.discogs.com"}


def test_the_schema_is_the_switch_for_which_fields_are_offered(client, night, monkeypatch):
    english(client, night)
    configure_discogs(client)
    use(monkeypatch, mb_night(), discogs_night())
    assert not {"BARCODE", "CATALOGNUMBER", "COMPILATION", "MUSICBRAINZ_ALBUMID"} & set(by_tag(lookup(client, night)))
    set_schema(client, ["TITLE", "ALBUMARTIST"], EXTENDED)
    f = by_tag(lookup(client, night))
    assert f["BARCODE"]["value"] == BARCODE and f["CATALOGNUMBER"]["value"] == "ABC-1"
    assert (f["MUSICBRAINZ_ALBUMID"]["value"], f["MUSICBRAINZ_RELEASEGROUPID"]["value"], f["MUSICBRAINZ_ALBUMARTISTID"]["value"]) == (MB_ID, RG_ID, ARTIST_ID)
    assert "COMPILATION" not in f and "DATE" not in f  # not a compilation; DATE is no longer in the schema
    # a tag out of the schema disappears again
    set_schema(client, ["TITLE"], ["GENRE"])
    assert list(by_tag(lookup(client, night))) == ["GENRE"]


def test_compilation_comes_with_various_artists(client, night, monkeypatch):
    english(client, night)
    set_schema(client, ["ALBUMARTIST"], ["COMPILATION", "MUSICBRAINZ_ALBUMARTISTID"])
    use(monkeypatch, mb_night(various=True))
    f = by_tag(lookup(client, night))
    assert (f["ALBUMARTIST"]["value"], f["COMPILATION"]["value"], f["COMPILATION"]["ticked"]) == ("Various Artists", "1", True)
    assert "MUSICBRAINZ_ALBUMARTISTID" not in f  # there is no one artist


def test_only_what_is_missing_on_at_least_one_track_is_offered(client, night, monkeypatch):
    ids = english(client, night)
    use(monkeypatch, mb_night())
    first = ids["T11"]
    edit(client, first, [{"op": "set", "key": "LABEL", "values": ["Mine"]}])
    assert not lookup(client, night)["confirmed"]
    f = by_tag(lookup(client, night, release=MB_REF))
    assert f["LABEL"]["ticked"] is False
    assert f["LABEL"]["track_ids"] == sorted(v for k, v in ids.items() if k != "T11")
    assert f["LABEL"]["scope"] == "tracks" and f["LABEL"]["current"] == ["Mine"]
    for tid in ids.values():
        edit(client, tid, [{"op": "set", "key": "LABEL", "values": ["Mine"]}])
    assert "LABEL" not in by_tag(lookup(client, night))


def test_group_and_edition_fields_need_a_confirmed_release(client, night, monkeypatch):
    english(client, night, date="1999-01-01")  # the stores date the album 2020: only the track count agrees (low)
    set_schema(client, ["TITLE"], ["GENRE", "ORIGINALDATE", "LABEL", "ALBUMARTIST", "BARCODE"])
    configure_discogs(client)
    use(monkeypatch, mb_night(), discogs_night())
    body = lookup(client, night)
    assert body["chosen"] == MB_REF and body["confirmed"] is False
    assert {r["confidence"] for r in body["release_candidates"]} == {"low"}
    f = by_tag(body)
    # a low-confidence match that is not the user's pick may be another album: NO field at all (not even the release
    # group date; deliberate change of the first version, which still offered ORIGINALDATE and GENRE unticked)
    assert f == {} and body["differs"] == []
    # Picking Discogs confirms its fields. The MusicBrainz group is unrelated.
    f = by_tag(lookup(client, night, release=DISCOGS_REF))
    assert list(f) == ["ALBUMARTIST", "LABEL", "GENRE"]
    assert f["LABEL"]["value"] == "Night Label" and not any(row["ticked"] for row in f.values())
    # picking the MusicBrainz edition confirms it
    body = lookup(client, night, release=f"musicbrainz:{MB_ID}")
    f = by_tag(body)
    assert body["chosen"] == f"musicbrainz:{MB_ID}" and body["confirmed"] is True
    assert (f["LABEL"]["source"], f["LABEL"]["ticked"], f["BARCODE"]["value"], f["ORIGINALDATE"]["ticked"]) == ("musicbrainz", False, BARCODE, False)
    assert f["GENRE"]["ticked"] is False


@pytest.mark.parametrize(
    ("precision", "mb_date", "expected"),
    [("year", "2020-05-01", "2020"), ("full", "2020-05-01", "2020-05-01"), ("keep", "2020-05", "2020-05"),
     ("full", "2020-05", None), ("year", "2020-05", "2020")],
)
def test_date_is_canonical_under_the_current_precision(client, night, monkeypatch, precision, mb_date, expected):
    english(client, night)
    assert client.put("/api/settings/general", json={"date_precision": precision}).status_code == 200
    use(monkeypatch, mb_night(date=mb_date))
    f = by_tag(lookup(client, night))
    if expected is None:
        assert "DATE" not in f  # an unusable remote value is dropped, never proposed
    else:
        assert f["DATE"]["value"] == expected and f["DATE"]["ticked"] is True
    assert client.put("/api/settings/general", json={"date_precision": "year"}).status_code == 200


def test_an_unusable_remote_value_is_dropped(client, night, monkeypatch):
    english(client, night)
    set_schema(client, ["TITLE"], ["BARCODE", "LABEL"])
    use(monkeypatch, mb_night(barcode="12345"))  # not an EAN
    assert list(by_tag(lookup(client, night))) == ["LABEL"]


# ------------------------------------------------------------------ identity


def test_a_barcode_hit_does_not_override_a_date_conflict(client, night, monkeypatch):
    english(client, night, date="1999-01-01", barcode=BARCODE)  # the date does not agree: a search would say "low"
    net = use(monkeypatch, mb_night())
    body = lookup(client, night)
    assert body["by_barcode"] is True and body["barcode"] == BARCODE and body["confirmed"] is False
    assert {r["confidence"] for r in body["release_candidates"]} == {"low"}
    assert body["chosen"] == f"musicbrainz:{MB_ID}"
    assert any("barcode%3A" + BARCODE in c for c in net.hosts("musicbrainz.org"))
    assert any("release%3A" in c for c in net.calls)
    assert body["fields"] == []


def test_no_barcode_hit_falls_back_to_the_search(client, night, monkeypatch):
    english(client, night, barcode="5012345678900")
    net = use(monkeypatch, mb_night())
    body = lookup(client, night)
    assert body["by_barcode"] is False and body["chosen"] == MB_REF
    assert any("release%3A" in c for c in net.calls)


def test_a_release_the_barcode_did_not_find_is_looked_up_by_search(client, night, monkeypatch):
    english(client, night, barcode=BARCODE)
    configure_discogs(client)
    use(monkeypatch, mb_night(), discogs_night())
    body = lookup(client, night, release=MB_REF)
    assert body["by_barcode"] is True and body["chosen"] == MB_REF
    assert body["asked"] == ["MusicBrainz", "Discogs"]
    body = lookup(client, night, release=DISCOGS_REF)
    assert body["by_barcode"] is False and body["chosen"] == DISCOGS_REF
    assert body["asked"] == ["MusicBrainz", "Discogs"]


def test_nothing_found_and_offline_errors_are_answers_not_failures(client, night, monkeypatch):
    english(client, night)
    configure_discogs(client)
    net = use(monkeypatch)  # every call is a 404
    body = lookup(client, night)
    assert body["fields"] == [] and body["chosen"] is None and body["release_candidates"] == []
    assert {e["source"] for e in body["errors"]} == {"discogs", "musicbrainz"}
    net.fail["api.discogs.com"] = urllib.error.URLError("down")
    net.fail["musicbrainz.org"] = urllib.error.URLError("down")
    body = lookup(client, night, q="Other")
    assert body["fields"] == [] and {e["source"] for e in body["errors"]} == {"discogs", "musicbrainz"}
    assert client.get("/api/albums/99999/online-fill").status_code == 404


def test_the_detail_of_a_failing_musicbrainz_is_an_error_and_the_other_sources_still_answer(client, night, monkeypatch):
    english(client, night)
    set_schema(client, ["ALBUMARTIST"], ["GENRE", "ORIGINALDATE"])
    mb = mb_night()
    configure_discogs(client)
    use(monkeypatch, discogs_night(), lambda u: None if urlsplit(u).path.endswith("/release/" + MB_ID) else mb(u))
    body = lookup(client, night)
    assert [e["source"] for e in body["errors"]] == ["musicbrainz"]
    assert list(by_tag(body)) == ["ALBUMARTIST", "GENRE"]


def test_the_network_is_only_used_on_demand_and_sends_no_file_names(client, night, monkeypatch):
    net = use(monkeypatch, mb_night())
    english(client, night, barcode=BARCODE)
    client.get("/api/albums")
    client.get("/api/tracks")
    client.get("/api/workspace")
    assert net.calls == []  # opening, editing and listing never ask online
    lookup(client, night, q="Yuki")
    assert net.calls and not any(".flac" in c.lower() or "Acquisti" in c for c in net.calls)


def test_discogs_is_not_asked_without_a_token(client, night, monkeypatch):
    english(client, night)
    net = use(monkeypatch, mb_night())
    body = lookup(client, night)
    assert body["sources"] == {"discogs": "not_configured"} and body["asked"] == ["MusicBrainz"]
    assert {urlsplit(url).netloc for url in net.calls} == {"musicbrainz.org"}
    assert "GENRE" not in by_tag(body)


# ------------------------------------------------------------------ the picked release


def test_the_picked_release_is_stored_per_album_and_goes_with_the_workspace(client, night, monkeypatch):
    english(client, night)
    configure_discogs(client)
    use(monkeypatch, mb_night(), discogs_night())
    engine = client.app.state.engine
    assert lookup(client, night)["chosen"] == MB_REF
    with Session(engine) as s:
        assert s.exec(select(AlbumRelease)).all() == []
    lookup(client, night, release=DISCOGS_REF)
    with Session(engine) as s:
        assert [(r.album_id, r.release) for r in s.exec(select(AlbumRelease)).all()] == [(night, DISCOGS_REF)]
    assert lookup(client, night)["chosen"] == DISCOGS_REF
    assert lookup(client, night, release="not a release")["chosen"] == DISCOGS_REF
    lookup(client, night, release=MB_REF)
    with Session(engine) as s:
        assert [r.release for r in s.exec(select(AlbumRelease)).all()] == [MB_REF]
    assert client.delete("/api/workspace", params={"discard": "true"}).status_code == 204
    with Session(engine) as s:
        assert s.exec(select(AlbumRelease)).all() == []


def test_the_international_titles_review_starts_from_the_stored_release_and_stores_its_pick(client, night, monkeypatch):
    english(client, night)
    configure_discogs(client)
    use(monkeypatch, mb_night(), discogs_night())
    url = f"/api/albums/{night}/intl-titles"
    assert client.get(url).json(raw=True)["chosen"] == MB_REF
    lookup(client, night, release=DISCOGS_REF)
    assert client.get(url).json(raw=True)["chosen"] == DISCOGS_REF
    assert client.get(url, params={"release": MB_REF}).json(raw=True)["chosen"] == MB_REF
    assert lookup(client, night)["chosen"] == DISCOGS_REF
    assert client.post(url, params={"release": MB_REF}).json(raw=True)["chosen"] == MB_REF
    assert lookup(client, night)["chosen"] == MB_REF


def test_a_disabled_itunes_release_does_not_block_barcode_or_edition_review(client, night, monkeypatch):
    english(client, night, date="1999", barcode=BARCODE)
    legacy_ref = "itunes:77"
    with Session(client.app.state.engine) as s:
        workspace = s.exec(select(Workspace)).one()
        s.add(AlbumRelease(workspace_id=workspace.id, album_id=night, release=legacy_ref))
        s.commit()
        assert of.stored_release(s, night) is None
    net = use(monkeypatch, mb_night())
    body = lookup(client, night)
    assert body["by_barcode"] is True and body["chosen"] == MB_REF
    body = lookup(client, night, release=legacy_ref)
    assert body["by_barcode"] is True and body["chosen"] == MB_REF
    assert lookup(client, night, mode="edition", release=legacy_ref)["fields"] == []
    calls = len(net.calls)
    response = client.get(f"/api/albums/{night}/edition-evidence", params={"release": legacy_ref})
    assert response.status_code == 422 and response.json(raw=True)["detail"]["code"] == "edition.itunes_unavailable"
    assert len(net.calls) == calls
    assert {urlsplit(url).netloc for url in net.calls} == {"musicbrainz.org"}
    lookup(client, night, release=MB_REF)
    with Session(client.app.state.engine) as s:
        assert [r.release for r in s.exec(select(AlbumRelease)).all()] == [MB_REF]


# ------------------------------------------------------------------ apply


def test_apply_writes_one_undoable_changeset_and_never_overwrites(client, night, monkeypatch):
    ids = english(client, night)
    keep = ids["T11"]
    edit(client, keep, [{"op": "set", "key": "LABEL", "values": ["Mine"]}])
    before = client.get("/api/workspace").json()
    url = f"/api/albums/{night}/online-fill/apply"
    allids = sorted(ids.values())
    r = client.post(url, json={"edits": [
        {"tag": "label", "value": "Moon Records", "track_ids": allids, "source": "musicbrainz"},
        {"tag": "DATE", "value": "2020-05-01T07:00:00Z", "track_ids": allids, "source": "discogs"},
        {"tag": "GENRE", "value": "Pop", "track_ids": [ids["T12"]]},
    ]})
    assert r.status_code == 200, r.text
    raw = r.json(raw=True)
    assert raw["changeset"]["label"]["code"] == "cs.online_fill"
    assert raw["tags_written"] == 8 and raw["skipped"] == 1  # the track that already had a LABEL
    assert tags_of(client, keep)["LABEL"] == ["Mine"]  # never overwritten
    assert tags_of(client, ids["T12"])["LABEL"] == ["Moon Records"] and tags_of(client, ids["T12"])["GENRE"] == ["Pop"]
    assert T.get_values(tags_of(client, keep), "DATE") == ["2020"]  # canonical under the "year" precision
    assert "GENRE" not in tags_of(client, ids["T21"])
    assert client.get("/api/workspace").json()["undo_label"] == r.json()["changeset"]["label"]
    assert client.post("/api/workspace/undo").status_code == 200  # ONE undo takes it all back
    assert client.get("/api/workspace").json()["undo_label"] == before["undo_label"]
    assert T.find_key(tags_of(client, ids["T12"]), "GENRE") is None and tags_of(client, keep)["LABEL"] == ["Mine"]
    assert client.post("/api/workspace/redo").status_code == 200
    assert tags_of(client, ids["T12"])["GENRE"] == ["Pop"]
    # applying what is all there already changes nothing
    r = client.post(url, json={"edits": [{"tag": "GENRE", "value": "Rock", "track_ids": [ids["T12"]]}]})
    assert r.status_code == 200 and r.json()["changeset"] is None and tags_of(client, ids["T12"])["GENRE"] == ["Pop"]


def test_apply_validates_tags_against_the_schema_and_values_against_the_formats(client, night, monkeypatch):
    ids = english(client, night)
    other = tids(client, album_id(client, "Live"))
    foreign = next(iter(other.values()))
    url = f"/api/albums/{night}/online-fill/apply"
    one = [ids["T11"]]

    def post(tag: str, value: str, tracks: list[int] = one):
        return client.post(url, json={"edits": [{"tag": tag, "value": value, "track_ids": tracks}]})

    r = post("BARCODE", BARCODE)  # fillable, but not in the (default) schema: the whitelist would strip it
    assert r.status_code == 400 and r.json(raw=True)["detail"]["code"] == "online_fill.tag_invalid"
    assert post("COMMENT", "x").status_code == 400  # not in the schema
    assert post("TITLE", "x").status_code == 400  # in the schema, but nothing the sources fill
    assert post("DATE", "soon").status_code == 400 and post("GENRE", "  ").status_code == 400
    assert post("GENRE", "Pop", [foreign]).status_code == 400
    assert client.post(url, json={"edits": []}).status_code == 422
    assert tags_of(client, ids["T11"]).get("GENRE") is None
    set_schema(client, ["TITLE"], [*EXTENDED])
    assert post("BARCODE", "4006 3813 33931").status_code == 200
    assert tags_of(client, ids["T11"])["BARCODE"] == [BARCODE]  # written canonical
    assert post("BARCODE", "123").status_code == 400


def test_apply_is_refused_during_an_export(client, night, monkeypatch):
    ids = english(client, night)
    monkeypatch.setattr(client.app.state.exporter, "is_running", lambda: True)
    r = client.post(f"/api/albums/{night}/online-fill/apply", json={"edits": [{"tag": "GENRE", "value": "Pop", "track_ids": [ids["T11"]]}]})
    assert r.status_code == 409 and r.json(raw=True)["detail"]["code"] == "online_fill.export_running"
    assert "GENRE" not in tags_of(client, ids["T11"])


# ------------------------------------------------------------------ findings


def test_missing_tag_findings_get_a_secondary_online_action(client, night):
    english(client, night)
    set_schema(client, ["TITLE", "ALBUMARTIST", "ARTIST", "ALBUM"], ["GENRE", "LABEL", "MOOD"])
    album = next(a for a in client.get("/api/albums").json(raw=True) if a["id"] == night)
    found = {f["key"]: f for f in album["findings"]}
    for key, tag in (("tag_missing:ALBUMARTIST", "ALBUMARTIST"), ("tag_recommended:LABEL", "LABEL"), ("tag_recommended:GENRE", "GENRE")):
        act = found[key]["action"]
        assert act["type"] == "focus" and act["tag"] == tag  # the first action is unchanged
        sec = act["secondary"]
        assert len(sec) == 1 and sec[0]["type"] == "review" and sec[0]["review_kind"] == "online_fill" and sec[0]["tag"] == tag
        assert sec[0]["label"]["code"] == "finding.act.online_fill"
    assert "secondary" not in found["tag_recommended:MOOD"]["action"]  # nothing fills a mood


def test_the_secondary_action_needs_the_tag_in_the_schema():
    schema = {"required": ["ALBUMARTIST"], "recommended": ["GENRE"]}
    assert missing_tag_action("genre", schema)["secondary"][0]["tag"] == "GENRE"
    assert "secondary" not in missing_tag_action("LABEL", schema)  # fillable, not in the schema
    assert "secondary" not in missing_tag_action("TITLE", {"required": ["TITLE"], "recommended": []})
    assert "secondary" not in missing_tag_action("GENRE", None)
    assert of.offers("MUSICBRAINZ_ALBUMID", {"required": [], "recommended": ["MUSICBRAINZ_ALBUMID"]})


# ------------------------------------------------------------------ migration and messages


def test_migration_0030_up_and_down(tmp_path):
    engine = make_engine(tmp_path / "m.db")
    run_migrations(engine)
    assert "albumrelease" in inspect(engine).get_table_names()
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0029")
    assert "albumrelease" not in inspect(engine).get_table_names()
    run_migrations(engine)
    assert "albumrelease" in inspect(engine).get_table_names()


def test_edition_evidence_reads_tracklist_without_storing_release(client, library, monkeypatch):
    open_ws(client)
    aid = album_id(client, "Night")

    def mb_edition(url: str) -> Any:
        if urlsplit(url).path.endswith("/release/" + MB_ID):
            return {
                "barcode": BARCODE,
                "label-info": [{"catalog-number": "N-1", "label": {"name": "Edition Records"}}],
                "media": [{"position": 1, "tracks": [
                    {"position": 1, "title": "Version one", "recording": {"length": 101250}},
                    {"position": 2, "recording": {"title": "Version two"}},
                ]}],
            }
        return None

    use(monkeypatch, mb_edition)
    response = client.get(f"/api/albums/{aid}/edition-evidence", params={"release": f"musicbrainz:{MB_ID}"})
    assert response.status_code == 200
    data = response.json()
    assert data["facts"] == {"BARCODE": BARCODE, "CATALOGNUMBER": "N-1", "LABEL": "Edition Records"}
    assert [(r["disc"], r["number"], r["title"], r["duration"]) for r in data["tracks"]] == [
        (1, 1, "Version one", 101.25), (1, 2, "Version two", None),
    ]
    assert data["error"] is None
    engine = client.app.state.engine
    with Session(engine) as session:
        assert of.stored_release(session, aid) is None
    assert client.get(f"/api/albums/{aid}/edition-evidence", params={"release": "discogs:../2"}).status_code == 422


def test_edition_review_requires_a_pick_and_checks_reviewed_values(client, library, monkeypatch):
    open_ws(client)
    aid = album_id(client, "Night")
    ids = list(english(client, aid, date="2020-05-01").values())
    edit(client, ids[0], [{"op": "set", "key": "LABEL", "values": ["Current Records"]}])
    use(monkeypatch, mb_night())

    assert not lookup(client, aid, mode="edition")["fields"]
    picked = f"musicbrainz:{MB_ID}"
    result = lookup(client, aid, mode="edition", release=picked)
    missing = next(f for f in result["fields"] if f["tag"] == "LABEL")
    replace = next(f for f in result["differs"] if f["tag"] == "LABEL")
    assert result["chosen"] == picked
    assert not any(row["ticked"] for row in result["fields"] + result["differs"])
    assert missing["track_ids"] == ids[1:]
    assert replace["expected"] == {str(ids[0]): ["Current Records"]}
    assert replace["value"] == "Moon Records"
    assert all(row["source"] == "musicbrainz" for row in result["fields"] + result["differs"])

    payload = {"release": picked, "edits": [missing, {**replace, "replace": True}]}
    edit(client, ids[0], [{"op": "set", "key": "LABEL", "values": ["New Local Records"]}])
    refused = client.post(f"/api/albums/{aid}/online-fill/apply", json=payload)
    assert refused.status_code == 409
    assert "LABEL" not in tags_of(client, ids[1])

    result = lookup(client, aid, mode="edition", release=picked)
    replace = next(f for f in result["differs"] if f["tag"] == "LABEL")
    payload["edits"] = [{**replace, "replace": True}]
    applied = client.post(f"/api/albums/{aid}/online-fill/apply", json=payload)
    assert applied.status_code == 200 and applied.json()["tags_written"] == 1
    assert tags_of(client, ids[0])["LABEL"] == ["Moon Records"]
    assert client.post("/api/workspace/undo").status_code == 200
    assert tags_of(client, ids[0])["LABEL"] == ["New Local Records"]


@pytest.mark.parametrize("first_release", ["2019-12-24", ""])
def test_edition_review_distinguishes_edition_and_original_dates(client, library, monkeypatch, first_release):
    open_ws(client)
    aid = album_id(client, "Night")
    ids = list(english(client, aid, date="2019-12-24").values())
    use(monkeypatch, mb_night(date="2020-05-01", first=first_release))
    picked = f"musicbrainz:{MB_ID}"
    result = lookup(client, aid, mode="edition", release=picked)
    edition_date = next(row for row in result["differs"] if row["tag"] == "DATE")
    assert edition_date["value"] == "2020"  # workspace's year precision
    assert edition_date["current"] == ["2019-12-24"]
    originals = [row for row in result["fields"] if row["tag"] == "ORIGINALDATE"]
    if not first_release:
        assert not originals
        return
    assert [row["value"] for row in originals] == ["2019-12-24"]
    applied = client.post(f"/api/albums/{aid}/online-fill/apply", json={"release": picked, "edits": originals})
    assert applied.status_code == 200 and applied.json()["tags_written"] == len(ids)
    assert tags_of(client, ids[0])["DATE"] == ["2019-12-24"]
    assert tags_of(client, ids[0])["ORIGINALDATE"] == ["2019-12-24"]


def test_discogs_master_date_is_not_an_edition_date():
    release = of.ident.Release(
        "discogs", "123", "Night", "Yuki", "2019", 1, "full",
        of.Msg("intl.detail_bare", where="Discogs"), raw={"rec": {}},
    )
    schema = {"required": ["DATE"], "recommended": ["ORIGINALDATE"], "keep": []}
    assert of.edition_fields({1: {}}, release, None, schema, "keep") == ([], [])


def test_shared_barcode_does_not_confirm_wrong_track_count(client, night, monkeypatch):
    english(client, night, barcode=BARCODE)
    use(monkeypatch, mb_night(count=5))
    result = lookup(client, night)
    assert result["by_barcode"] and not result["confirmed"]
    assert result["fields"] == []


def test_standard_names_respect_alignment_and_local_credits():
    from flacflow.core import album_credits
    from flacflow.core.online.identity import AlbumIn, Release, RemoteTrack, TrackIn
    from flacflow.i18n import Msg

    titles = ["RiverSong", "Intro (Live)", "Overture", "", "Wrong recording", "Finale"]
    album = AlbumIn("A", "A", "Album", "", [
        TrackIn(i, 1, i, 120, title, recording_id="old" if i == 5 else "")
        for i, title in enumerate(titles, 1)
    ])
    tags = {t.id: {"TITLE": [t.title], "ARTIST": ["A", "B"], "ALBUM": ["Album"]} for t in album.tracks}
    tags[6]["TITLE_INTL"] = ["Final"]
    release = Release("discogs", "77", "Album", "Various Artists", "", 6, "full", Msg("intl.detail_bare"))
    release.tracklist = [
        RemoteTrack(1, i, 160 if i == 3 else 120, title, "B & A", recording_id="new")
        for i, title in enumerate(["River Song", "Intro", "OVERTURE", "New", "Other", "Outro"], 1)
    ]
    rows = of.name_fields(album, tags, release, {"required": ["TITLE", "ARTIST", "ALBUM"], "recommended": []})
    assert [(r["track_ids"], r["name_class"], r["ticked"]) for r in rows] == [
        ([1], "style", True), ([2], "warning", False), ([3], "warning", False), ([4], "missing", True),
    ]
    assert album_credits.edition_ops({"ARTIST": ["A & B"], "ARTISTS": ["A", "B"]}, "ARTIST", "B & A") is None


def test_refresh_uses_saved_markets_and_rechecks_each_catalog(client, night, monkeypatch):
    from flacflow.core.online import http

    english(client, night)
    configure_discogs(client)
    gates = []
    monkeypatch.setattr(http._itunes_window, "wait", lambda: gates.append("itunes"))
    net = use(monkeypatch, lambda url: {"releases": []} if urlsplit(url).netloc == "musicbrainz.org" else {"results": []})
    prefs = {"global": ["US", "JP"], "strict": True}

    def save():
        assert client.put("/api/settings/general", json={"edition_markets": prefs, "itunes_metadata": True}).is_success

    save()
    assert lookup(client, night)["edition_markets"] == prefs
    net.calls.clear()
    lookup(client, night)
    assert not net.calls
    prefs["global"].append("XW")
    save()
    for _ in range(2):
        gates.clear()
        net.calls.clear()
        result = lookup(client, night, refresh="true", mode="validate", q="artist:Yuki")
        assert result["edition_markets"] == prefs
        assert {urlsplit(u).netloc for u in net.calls} == {"musicbrainz.org", "api.discogs.com", "itunes.apple.com"}
        assert any("country:XW" in _q(u).get("query", "") for u in net.calls)
        stores = [_q(u)["country"] for u in net.calls if urlsplit(u).netloc == "itunes.apple.com"]
        assert set(stores) == {"us", "jp"} and len(gates) == len(stores)
    net.calls.clear()
    lookup(client, night, mode="validate", q="artist:Yuki")
    assert not net.calls
