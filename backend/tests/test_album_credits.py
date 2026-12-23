"""Album-local credit drafts, including projection through the actual file writers."""

import pytest
from conftest import hash_tree
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from test_alac_checksums_hooks import hires, needs_alac, put
from test_cleanup import album_id
from test_export import open_ws, plan, run_export
from test_export_opus_aac_playlists import needs_aac, needs_opus
from test_intl_titles import tags_of
from test_workspace_artist_credits import _edit, _track_id

from flacflow.core import album_credits, artist_credits
from flacflow.core import tags as T
from flacflow.core.export.artist_tags import destination_tags
from flacflow.core.export.lossy_encoder import atoms_to_tags
from flacflow.core.export.profiles import FlacConfig
from flacflow.core.intl_compose import DEFAULT_FORMAT
from flacflow.core.lossy import read_lossy
from flacflow.db.models import Track
from flacflow.main import create_app

KAZUMA = "陣内一真"
LATIN = "Kazuma Jinnouchi"
BAND = "RADWIMPS"


def _change(row, names, joins, variants, **kwargs):
    return {**{k: row[k] for k in ("tag", "original", "index", "track_ids")},
            "names": names, "joins": joins, "international": variants, **kwargs}


def _suzume(client, aid):
    api = f"/api/albums/{aid}/metadata-review"
    review = client.get(api + "/credits").json()
    album = next(c for c in review["credits"] if c["tag"] == "ALBUMARTIST")
    track = next(c for c in review["credits"] if c["tag"] == "ARTIST")
    return api, {"revision": review["review_revision"], "credit_edits": [
        _change(album, [BAND, KAZUMA], [", "], ["", LATIN]),
        _change(track, [KAZUMA, BAND], [", "], [LATIN, ""]),
    ]}


@pytest.mark.parametrize(("codec", "version"), [
    ("flac", ""), ("flac_lite", ""), ("mp3", "2.3"), ("mp3", "2.4"),
    pytest.param("opus", "", marks=needs_opus),
    pytest.param("aac", "", marks=needs_aac),
    pytest.param("alac", "", marks=needs_alac),
])
def test_suzume_preview_and_written_order(client, settings, codec, version):
    source = hires(settings, "Suzume")
    audio = FLAC(source)
    audio["ARTIST"] = [f"{KAZUMA}, {BAND},"]
    audio["ALBUMARTIST"] = [f"{BAND}, {KAZUMA}"]
    audio.save()
    snapshot = hash_tree(settings.source)
    open_ws(client)
    aid = album_id(client, "Suzume")
    dest = "opus" if codec in ("aac", "alac", "opus") else codec
    base = settings.export_mp3 if dest in ("mp3", "opus") else settings.export_flac
    options = {"enabled": True, "base_path": str(base), "intl_titles": "intl_both"}
    if dest == "opus":
        options["codec"] = codec
    if version:
        encoder = client.get("/api/encoder-profiles").json()[0]
        enc_id = encoder.pop("id")
        assert client.put(f"/api/encoder-profiles/{enc_id}", json={**encoder, "id3_version": version}).is_success
        options.update(encoder_profile_id=enc_id, artist_separator=" | ")
    profile = put(client, **{dest: options})
    url, draft = _suzume(client, aid)
    before = client.get(url + "/credits").json()
    preview = client.post(url + "/preview", json=draft)
    assert preview.is_success, preview.text
    assert client.get(url + "/credits").json() == before
    output = next(out for out in preview.json()["destinations"] if out["format"] == dest
                  and out["profile_id"] == profile["id"])["outputs"][0]
    expected = {
        "ALBUMARTIST": [f"{BAND}, {LATIN}"], "ARTIST": [f"{LATIN}, {BAND}"],
        "ALBUMARTISTS": [f"{BAND} | {LATIN}"] if version == "2.3" else [BAND, LATIN],
        "ARTISTS": [f"{LATIN} | {BAND}"] if version == "2.3" else [LATIN, BAND],
        "ARTIST_ORIGINAL": [f"{KAZUMA}, {BAND}"], "ARTIST_INTL": [f"{LATIN}, {BAND}"],
    }
    expected["ALBUMARTISTS_INTL"] = expected["ALBUMARTISTS"]
    expected["ARTISTS_INTL"] = expected["ARTISTS"]
    workspace = client.post(url + "/preview", json={**draft, "matrix": True}).json()["tracks"][0]["after"]
    assert workspace["ALBUMARTISTS_INTL"] == [BAND, LATIN]
    assert workspace["ARTISTS_INTL"] == [LATIN, BAND]
    assert {k: output["tags"].get(k) for k in expected} == expected
    response = client.post(url + "/apply", json=draft)
    assert response.is_success, response.text
    after = client.get(url + "/credits").json()["credits"]
    assert all(c["confirmed"] and c["origin"] == "manual" for c in after)
    assert after[0]["artist_ids"] == after[1]["artist_ids"][::-1]
    pl = plan(client, [dest], [aid], profile)
    assert pl["ok"], pl
    run = run_export(client, pl)
    assert run["totals"]["verified"] == 1, run
    file = base / pl["items"][0]["path"]
    if codec in ("flac", "flac_lite"):
        actual = dict(FLAC(file))
    elif codec == "mp3":
        _, actual, _ = read_lossy(file)
    elif codec == "opus":
        actual = dict(OggOpus(file))
    else:
        actual = atoms_to_tags(MP4(file).tags)
    tags = {k.upper(): v for k, v in actual.items()}
    assert {k: tags.get(k) for k in expected} == expected
    assert not any(k.startswith("FLACFLOW_") for k in tags)
    assert hash_tree(settings.source) == snapshot


def test_local_group_correction_undo_redo_and_reopen(client, settings, library):
    open_ws(client)
    album = album_id(client, "Night")
    first, second = [_track_id(client, album, i) for i in range(2)]
    group = "Earth, Wind & Fire"
    source = group + " feat. Stevie Wonder,"
    for tid in (first, second):
        _edit(client, tid, ARTIST=[source])
    url = f"/api/albums/{album}/metadata-review"
    original = client.get(url + "/credits").json()
    row = next(r for r in original["credits"] if r["original"] == source)
    assert row["track_ids"] == [first, second] and row["names"] == [source] and not row["confirmed"]
    correction = _change(row, [group, "Stevie Wonder"], [" feat. "], ["", ""], track_ids=[second])
    draft = {"revision": original["review_revision"], "credit_edits": [correction],
             "intl_edits": [{"tag": "TITLE", "track_ids": [first], "value": "A new title"}]}
    assert client.post(url + "/apply", json=draft).is_success
    assert T.get_values(tags_of(client, first), "ARTIST") == [source]
    assert tags_of(client, first)["TITLE_INTL"] == ["A new title"]
    assert tags_of(client, second)["ARTISTS"] == [group, "Stevie Wonder"]
    assert T.get_values(tags_of(client, second), "ARTIST") == [source[:-1]]
    assert "ARTIST_INTL" not in tags_of(client, second)
    updated = client.get(url + "/credits").json()
    assert next(r for r in updated["credits"] if r["original"] == source[:-1])["roles"] == ["lead", "featured"]
    with TestClient(create_app(settings)) as restarted:
        assert restarted.get(url + "/credits").json() == updated
        assert restarted.post("/api/workspace/undo").is_success
        assert restarted.get(url + "/credits").json() == original
        assert "TITLE_INTL" not in tags_of(restarted, first)
        assert restarted.post("/api/workspace/redo").is_success
        assert restarted.get(url + "/credits").json() == updated


def test_repeated_names_mismatched_list_and_stale_edits(client, library):
    open_ws(client)
    album = album_id(client, "Night")
    tid = _track_id(client, album)
    _edit(client, tid, ARTIST=["春", "春"], ARTISTS=["Keep", "This"])
    url = f"/api/albums/{album}/metadata-review"
    data = client.get(url + "/credits").json()
    rows = [r for r in data["credits"] if r["original"] == "春"]
    one, two = rows
    assert one["artist_ids"] != two["artist_ids"]
    assert all(r["ambiguous"] and r["plural_conflict"] for r in rows)
    edit = _change(two, ["春"], [], ["Haru"])
    body = {"revision": data["review_revision"], "credit_edits": [edit]}
    for bad in (dict(edit, index=2), dict(edit, original="冬"), dict(edit, track_ids=[_track_id(client, album_id(client, "Live"))])):
        assert client.post(url + "/apply", json={**body, "credit_edits": [edit, bad]}).status_code == 409
    assert client.post(url + "/apply", json={**body, "credit_edits": [edit, edit]}).status_code == 409
    assert client.post(url + "/apply", json={**body, "credit_edits": [dict(edit, joins=[" & "])]}).status_code == 422
    assert client.get(url + "/credits").json() == data
    assert client.post(url + "/apply", json=body).is_success
    assert tags_of(client, tid)["ARTIST_INTL"] == ["春", "Haru"]
    assert tags_of(client, tid)["ARTISTS"] == ["Keep", "This"]
    assert "ARTISTS_INTL" not in tags_of(client, tid)
    body["credit_edits"][0]["replace_plural"] = True
    assert client.post(url + "/apply", json=body).status_code == 409
    body["revision"] = client.get(url + "/credits").json()["review_revision"]
    assert client.post(url + "/apply", json=body).is_success
    assert tags_of(client, tid)["ARTISTS"] == ["春", "春"]
    assert tags_of(client, tid)["ARTISTS_INTL"] == ["春", "Haru"]


def test_unambiguous_reuse_legacy_layout_and_external_id_conflict():
    legacy = artist_credits.Credit(f"{BAND} × {KAZUMA}", [1], ["", LATIN])
    tags = {"ARTIST": [KAZUMA], "ALBUMARTIST": [legacy.original], "ALBUMARTIST_INTL": [legacy.alternate],
            artist_credits.layout_key("ALBUMARTIST"): [legacy.serialized()]}
    row, album = album_credits.review(1, [Track(id=1, current_tags=tags, original_tags=tags)])
    assert row["artist_ids"][0] == album["artist_ids"][1]
    assert row["suggested_international"] == [LATIN] and row["international"] == [""]
    assert album["origin"] == "layout" and album["joins"] == [" × "]
    tracks = []
    for i in (1, 2):
        tags = {"ARTIST": ["春"], "MUSICBRAINZ_ARTISTID": [f"00000000-0000-4000-8000-{i:012d}"]}
        tracks.append(Track(id=i, current_tags=tags, original_tags=tags))
    a, b = album_credits.review(1, tracks)
    assert a["ambiguous"] and b["ambiguous"] and a["artist_ids"] != b["artist_ids"]
    assert a["external_ids"][0].startswith("musicbrainz:")


def test_plural_evidence_and_custom_join_in_keep_mode():
    tags = {"ARTIST": ["春 feat. 秋"], "ARTISTS": ["春", "秋"], "ARTIST_INTL": ["Spring feat. Autumn"]}
    row, = album_credits.review(1, [Track(id=1, current_tags=tags, original_tags=tags)])
    assert row["origin"] == "plural" and not row["confirmed"]
    assert row["names"] == ["春", "秋"] and row["international"] == ["Spring", "Autumn"]
    layout = artist_credits.manual(["春", " presents ", "秋"], ["Spring", "Autumn"])
    tags.update(ARTIST=[layout.original], ARTIST_INTL=[layout.alternate], FLACFLOW_ARTIST_CREDIT_LAYOUT=[layout.serialized()])
    final = destination_tags(tags, FlacConfig(artist_mode="keep", intl_titles="compose"), DEFAULT_FORMAT)
    assert final["ARTISTS"] == ["春 (Spring)", "秋 (Autumn)"]
    assert final["ARTIST"] == ["春 (Spring) presents 秋 (Autumn)"]


def test_scoped_name_suggestion_provenance(client, library, monkeypatch):
    from sqlmodel import Session, select
    from test_intl_titles import japanese, mb_id, mb_release, mb_releases, use

    from flacflow.core import intl_titles
    from flacflow.db.models import Changeset

    open_ws(client)
    aid = album_id(client, "Night")
    ids = japanese(client, aid)
    original = "ユキ feat. 秋"
    _edit(client, ids["二"], ARTIST=[original])
    release = mb_release(77, "Night", [[(1, "One"), (2, "Two")], [(3, "Three"), (4, "Four")]])
    release["artist-credit"] = [{"name": "Yuki"}]
    release["media"][0]["tracks"][1]["recording"]["artist-credit"] = [
        {"artist": {"id": mb_id(123), "name": "秋", "aliases": [{"name": "Aki", "locale": "en"}]}}
    ]
    intl_titles.clear_cache()
    use(monkeypatch, mb_releases([release]))
    url = f"/api/albums/{aid}"
    response = client.get(url + "/intl-titles").json()
    intl_titles.clear_cache()
    alt = next(c for c in response["artist_credits"] if c["original"] == original)["suggestions"]["秋"][0]
    assert alt["artist_ref"] == f"musicbrainz:{mb_id(123)}"
    edit = {"tag": "ARTIST", "original": original, "track_ids": [ids["二"]], "index": 0,
            "names": ["ユキ", "秋"], "joins": [" feat. "], "international": ["", "Aki"],
            "variant_sources": [None, alt["proposal_id"]]}
    draft = {"revision": response["review_revision"], "credit_edits": [edit]}
    endpoint = url + "/metadata-review"
    for bad in (dict(edit, international=["", "Wrong"]), dict(edit, variant_sources=[alt["proposal_id"], None])):
        assert client.post(endpoint + "/preview", json={**draft, "credit_edits": [bad]}).status_code == 409
    assert client.post(endpoint + "/apply", json=draft).is_success
    with Session(client.app.state.engine) as session:
        decision = session.exec(select(Changeset).order_by(Changeset.seq.desc())).first().review
        evidence = decision["credit_edits"][0]["evidence"]["1"]
        assert evidence["artist_ref"] == alt["artist_ref"] and evidence["source"] == "musicbrainz"


def test_artist_spelling_survives_apply_and_reopen(client, library):
    open_ws(client)
    aid = album_id(client, "Night")
    tid = client.get(f"/api/albums/{aid}/tracks").json()["tracks"][0]["id"]
    _edit(client, tid, ARTIST=["JYOCHO"], ALBUMARTIST=["JYOCHO"])
    endpoint = f"/api/albums/{aid}/metadata-review"
    review = client.get(endpoint + "/credits").json()
    edits = [_change(row, ["JYOCHO"], [], ["Jyocho"]) for row in review["credits"] if tid in row["track_ids"]]
    assert len(edits) == 2
    assert client.post(endpoint + "/apply", json={"revision": review["review_revision"], "credit_edits": edits}).is_success
    saved = tags_of(client, tid)
    for base in ("ARTIST", "ALBUMARTIST"):
        assert T.get_values(saved, base) == ["JYOCHO"]
        assert T.get_values(saved, base + "_INTL") == ["Jyocho"]
    reopened = client.get(endpoint + "/credits").json()["credits"]
    assert [r["international"] for r in reopened if tid in r["track_ids"]] == [["Jyocho"], ["Jyocho"]]
