"""Finding tiers and the provider used by the pipeline."""

from __future__ import annotations

from test_pipeline_api import albums_by_name, open_ws, providers_by_name, store, tracks_of  # noqa: F401

from flacflow.core import tiers
from flacflow.core.pipeline_service import aggregate_warnings
from flacflow.core.rules.base import RuleWarning
from flacflow.i18n import Msg


def test_tier_of_check_warnings():
    def tier(msg, severity="warning"):
        return tiers.check_tier({"message": msg, "severity": severity})

    assert tier(Msg("rule.tag_missing", tag="TRACKNUMBER")) == "block"
    assert tier(Msg("rule.num_missing")) == "block"
    assert tier(Msg("rule.tag_missing", tag="ALBUMARTIST")) == "decision"
    assert tier(Msg("rule.cons_variants", tag="ALBUM", n=2)) == "decision"
    assert tier(Msg("rule.num_duplicate", prefix="", n=1)) == "decision"
    assert tier(Msg("rule.tracktotal_differs", prefix="", total=3, count=2)) == "note"
    assert tier(Msg("rule.feat_to_split"), "info") == "note"
    agg = aggregate_warnings([RuleWarning(1, "check_required", Msg("rule.tag_missing", tag="ALBUMARTIST"))])
    assert agg[0]["tier"] == "decision"
    assert tiers.count_tiers([{"tier": "decision", "count": 3}, {"tier": "note"}]) == {"block": 0, "decision": 3, "note": 1}


def test_album_warning_tiers():
    assert tiers.missing_tag_tier("tracknumber") == "block"
    assert tiers.missing_tag_tier("TITLE") == "decision"
    assert "missing_tracknumber" not in tiers.ALBUM_WARNING_TIERS
    assert tiers.ALBUM_WARNING_TIERS["cover_folder_only"] == "decision"
    assert tiers.ALBUM_WARNING_TIERS["no_cover"] == "note"


def test_plan_tier_counts_join_existing_files_into_one_decision():
    present = Msg("destcheck.already_present", name="A", label="FLAC", total=3, folder="/x")
    dup = Msg("destcheck.duplicate", name="A", tracks=3, where="/y")
    c = tiers.plan_tiers(error_count=0, split_albums=1, existing=True, warnings=[present, present, dup, Msg("plan.forced_n", n=1)])
    assert c == {"block": 0, "decision": 2, "note": 2}  # the split album + the conflicts block
    assert tiers.plan_tiers(error_count=2, split_albums=0, existing=False, warnings=[])["block"] == 2


def test_album_summary_has_tiers(client, store):  # noqa: F811
    open_ws(client)
    a = albums_by_name(client)["Night Signals"]
    assert {f["key"]: f["tier"] for f in a["findings"]}.get("cover_folder_only") in (None, "decision")
    assert a["findings"] and all(f["tier"] in ("block", "decision", "note") for f in a["findings"])
    assert a["tiers"] == tiers.count_tiers([f for f in a["findings"] if not f["dismissed"]])


def test_pipeline_preview_uses_the_suggested_provider_and_apply_assigns_it(client, store):  # noqa: F811
    open_ws(client)
    night = albums_by_name(client)["Night Signals"]
    assert night["provider_id"] is None and night["suggested_provider_name"] == "OTOTOY"
    prev = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]]}).json()
    a = prev["albums"][0]
    assert a["provider_name"] == "OTOTOY" and a["provider_source"] == "suggested"
    assert a["suggested_provider_id"] == night["suggested_provider_id"]
    # nothing is assigned by a preview
    assert albums_by_name(client)["Night Signals"]["provider_id"] is None
    ap = client.post("/api/pipeline/apply", json={"album_ids": [night["id"]], "token": prev["token"]})
    assert ap.status_code == 200, ap.text
    after = albums_by_name(client)["Night Signals"]
    assert after["provider_id"] == night["suggested_provider_id"] and after["provider_reason"] is None
    # an assigned provider is reported as such
    again = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]]}).json()["albums"][0]
    assert again["provider_source"] == "assigned"


def test_pipeline_choice_in_the_dialog_overrides_and_none_means_common_only(client, store):  # noqa: F811
    open_ws(client)
    night = albums_by_name(client)["Night Signals"]
    none = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]], "providers": {str(night["id"]): None}}).json()
    assert none["albums"][0]["provider_id"] is None and none["albums"][0]["provider_source"] == "none"
    # the token follows the provider: a token computed without the choice does not apply with it
    sug = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]]}).json()
    r = client.post("/api/pipeline/apply", json={"album_ids": [night["id"]], "providers": {str(night["id"]): None}, "token": sug["token"]})
    assert r.status_code == 409
    bandcamp = providers_by_name(client)["Bandcamp"]["id"]
    chosen = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]], "providers": {str(night["id"]): bandcamp}}).json()
    assert chosen["albums"][0]["provider_name"] == "Bandcamp" and chosen["albums"][0]["provider_source"] == "chosen"
    r = client.post("/api/pipeline/apply", json={"album_ids": [night["id"]], "providers": {str(night["id"]): bandcamp}, "token": chosen["token"]})
    assert r.status_code == 200
    assert albums_by_name(client)["Night Signals"]["provider_id"] == bandcamp
    assert client.post("/api/pipeline/preview", json={"album_ids": [night["id"]], "providers": {str(night["id"]): 9999}}).status_code == 404


def test_export_plan_has_tier_counts(client, store, settings):  # noqa: F811
    open_ws(client)
    profile = client.get("/api/export-profiles").json()[0]
    pl = client.post("/api/export/plan", json={"profile_id": profile["id"], "destinations": ["flac"]}).json()
    assert set(pl["tiers"]) == {"block", "decision", "note"} and len(pl["warning_tiers"]) == len(pl["warnings"])
    assert pl["tiers"]["block"] == pl["error_count"]


def test_pipeline_pending_follows_the_pipeline(client, store):  # noqa: F811
    open_ws(client)
    night = albums_by_name(client)["Night Signals"]
    assert night["pipeline_pending"] is True  # OTOTOY's files have no disc / track numbers yet
    prev = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]]}).json()
    client.post("/api/pipeline/apply", json={"album_ids": [night["id"]], "token": prev["token"]})
    assert albums_by_name(client)["Night Signals"]["pipeline_pending"] is False


def test_missing_tags_are_one_kind_of_finding():
    from types import SimpleNamespace

    from flacflow.core import summary

    def trk(tags):
        return SimpleNamespace(current_tags=tags, sample_rate=44100, bit_depth=16, suggested_disc=None)

    tracks = [trk({"TITLE": ["a"], "TRACKNUMBER": ["1"]}), trk({"TITLE": [""], "ALBUM": ["x"]})]
    assert summary.album_missing_tags(tracks) == ["TRACKNUMBER", "TITLE"]
    codes = summary.album_warnings(tracks, True)
    assert "tag_missing" in codes and not {"missing_title", "missing_tracknumber"} & set(codes)
    items = summary.album_warning_items(codes, None, summary.album_missing_tags(tracks))
    assert [(i["code"], i["tag"], i["tier"]) for i in items if i["code"] == "tag_missing"] == [
        ("tag_missing", "TRACKNUMBER", "block"),
        ("tag_missing", "TITLE", "decision"),
    ]


def test_partial_cover_is_a_decision_until_all_tracks_are_covered():
    from types import SimpleNamespace

    from flacflow.core import summary

    tracks = [SimpleNamespace(current_tags={}, current_pictures=pics, sample_rate=44100, bit_depth=16, suggested_disc=None)
              for pics in ([{"type": 3}], [])]
    codes = summary.album_warnings(tracks, True)
    assert "partial_cover" in codes and tiers.ALBUM_WARNING_TIERS["partial_cover"] == "decision"
    tracks[1].current_pictures = [{"type": 3}]
    assert "partial_cover" not in summary.album_warnings(tracks, True)
