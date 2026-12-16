"""Catalog attribution in album review is bound to the returned evidence."""
from test_cleanup import album_id, open_ws
from test_intl_titles import _quiet_network, japanese, tags_of, tiny_mb, use  # noqa: F401


def test_catalog_attribution_binds_value_occurrence_and_evidence(client, library, monkeypatch):
    open_ws(client)
    aid = album_id(client, "Night")
    ids = japanese(client, aid)
    use(monkeypatch, tiny_mb())
    url = f"/api/albums/{aid}"
    response = client.get(url + "/intl-titles").json(raw=True)
    field = next(f for f in response["fields"] if f["current"] == "三")
    candidate = field["candidates"][0]
    evidence = {k: candidate[k] for k in ("kind", "status", "script", "subject", "release", "track_ref")}
    edit = {"tag": "TITLE", "track_ids": [ids["三"]], "value": "Three", "source": "musicbrainz", "evidence": evidence}
    payload = {"revision": response["review_revision"], "release": response["chosen"]}
    api = url + "/metadata-review"
    for change in (
        {"source": "itunes"}, {"source": None}, {"value": "Three (Live)"}, {"track_ids": [ids["二"]]},
        {"evidence": {**evidence, "market": "JP"}}, {"evidence": {**evidence, "track_ref": "another"}},
    ):
        forged = {**payload, "intl_edits": [{**edit, **change}]}
        assert client.post(api + "/preview", json=forged).status_code == 409
        assert client.post(api + "/apply", json=forged).status_code == 409
    assert "TITLE_INTL" not in tags_of(client, ids["三"])
    manual = {"tag": "TITLE", "track_ids": [ids["一"]], "value": "First"}
    valid = {**payload, "intl_edits": [edit, manual]}
    assert client.post(api + "/preview", json=valid).is_success
    assert client.post(api + "/apply", json=valid).is_success
    assert tags_of(client, ids["三"])["TITLE_INTL"] == ["Three"]
    assert tags_of(client, ids["一"])["TITLE_INTL"] == ["First"]
