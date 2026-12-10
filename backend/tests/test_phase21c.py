"""Phase 21c: sort_tags, compilation, {compilation}, DR / true peak / clipping, cover checks and crop."""

from __future__ import annotations

import io
import re

import numpy as np
import pytest
import synth
from conftest import hash_tree, jpeg_bytes
from mutagen.flac import FLAC, Picture
from PIL import Image
from sqlmodel import Session, select
from test_analysis import wait_analysis
from test_cleanup import open_ws
from test_rules import album, run, track

from flacflow.core import dynamics
from flacflow.core.providers import SEED_COMMON, add_suggested_rules, missing_suggested_rules
from flacflow.core.rules.sort_tags import _compile, sort_name
from flacflow.core.template import TemplateContext, parse, render_text
from flacflow.db.models import Rule

# ------------------------------------------------------------------ sort_tags


def sorted_of(artist, **params):
    r = run("sort_tags", album(track(1, {"ARTIST": artist if isinstance(artist, list) else [artist]})), **params)
    return r.tracks[0].tags


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("The Beatles", "Beatles, The"),
        ("the beatles", "beatles, the"),
        ("Il Volo", "Volo, Il"),
        ("Gli Statuto", "Statuto, Gli"),
        ("A Tribe Called Quest", "Tribe Called Quest, A"),
        ("L'Amour", "Amour, L'"),
        ("L’Amour", "Amour, L’"),
        ("l'amour", "amour, l'"),
        ("Theodore", "Theodore"),  # a word article needs a space after it
        ("The", "The"),  # nothing would remain
        ("A-ha", "A-ha"),
        ("I Am Kloot", "I Am Kloot"),  # "I" is not a default article
        ("Radiohead", "Radiohead"),
    ],
)
def test_sort_name(name, expected):
    assert sort_name(name, _compile(["The", "A", "An", "Il", "Lo", "La", "Gli", "Le", "L'"])) == expected


def test_sort_tags_fills_artistsort_and_albumartistsort():
    r = run(
        "sort_tags",
        album(track(1, {"ARTIST": ["The Beatles"], "ALBUMARTIST": ["Il Volo"], "TITLE": ["x"]})),
    )
    t = r.tracks[0].tags
    assert t["ARTISTSORT"] == ["Beatles, The"] and t["ALBUMARTISTSORT"] == ["Volo, Il"]


def test_sort_tags_never_overwrites_and_skips_unchanged():
    tags = sorted_of("The Beatles")
    assert tags["ARTISTSORT"] == ["Beatles, The"]
    r = run("sort_tags", album(track(1, {"ARTIST": ["The Beatles"], "ARTISTSORT": ["Fab Four"]})))
    assert r.tracks[0].tags["ARTISTSORT"] == ["Fab Four"]
    assert "ARTISTSORT" not in sorted_of("Radiohead")  # nothing to move: no sort tag written


def test_sort_tags_multivalue_per_value():
    tags = sorted_of(["The Beatles", "Elvis", "Il Volo"])
    assert tags["ARTISTSORT"] == ["Beatles, The", "Elvis", "Volo, Il"]


def test_sort_tags_composer_option_and_custom_articles():
    ctx = album(track(1, {"COMPOSER": ["The Weeknd"], "ARTIST": ["I Muvrini"]}))
    assert "COMPOSERSORT" not in run("sort_tags", ctx).tracks[0].tags
    t = run("sort_tags", ctx, composer=True, articles=["I", "The"]).tracks[0].tags
    assert t["COMPOSERSORT"] == ["Weeknd, The"] and t["ARTISTSORT"] == ["Muvrini, I"]


# ------------------------------------------------------------------ compilation


def test_compilation_various_artists():
    ctx = album(
        track(1, {"ARTIST": ["A"], "TITLE": ["x"]}),
        track(2, {"ARTIST": ["B"]}),
        track(3, {"ARTIST": ["a feat. C"]}),
    )
    r = run("compilation", ctx)
    for t in r.tracks:
        assert t.tags["ALBUMARTIST"] == ["Various Artists"] and t.tags["COMPILATION"] == ["1"]
    custom = run("compilation", ctx, value="Vari")
    assert custom.tracks[1].tags["ALBUMARTIST"] == ["Vari"]


def test_compilation_untouched_cases():
    one = album(track(1, {"ARTIST": ["A"]}), track(2, {"ARTIST": ["a"]}), track(3, {"ARTIST": ["A feat. B"]}))
    assert all("COMPILATION" not in t.tags and "ALBUMARTIST" not in t.tags for t in run("compilation", one).tracks)
    with_aa = album(track(1, {"ARTIST": ["A"], "ALBUMARTIST": ["Z"]}), track(2, {"ARTIST": ["B"]}))
    assert [t.tags.get("ALBUMARTIST") for t in run("compilation", with_aa).tracks] == [["Z"], None]
    denied = album(track(1, {"ARTIST": ["A"], "COMPILATION": ["0"]}), track(2, {"ARTIST": ["B"]}))
    assert all("ALBUMARTIST" not in t.tags for t in run("compilation", denied).tracks)


def test_compilation_flag_present_ensures_albumartist():
    ctx = album(
        track(1, {"ARTIST": ["A"], "COMPILATION": ["1"], "ALBUMARTIST": ["Mix"]}),
        track(2, {"ARTIST": ["A"]}),
        track(3, {"ARTIST": ["A"], "COMPILATION": ["1"]}),
    )
    r = run("compilation", ctx)
    assert [t.tags["ALBUMARTIST"] for t in r.tracks] == [["Mix"]] * 3  # the existing value wins
    assert [t.tags["COMPILATION"] for t in r.tracks] == [["1"]] * 3
    bare = album(track(1, {"ARTIST": ["A"], "COMPILATION": ["1"]}))
    assert run("compilation", bare).tracks[0].tags["ALBUMARTIST"] == ["Various Artists"]


# ------------------------------------------------------------------ seeding and suggestion


def test_seed_has_both_rules_enabled_in_new_installs(client):
    common = client.get("/api/providers").json()
    types = [r["type"] for r in common["common"]]
    assert "compilation" in types and "sort_tags" in types
    assert types.index("compilation") < types.index("tag_whitelist") < types.index("sort_tags")
    assert all(r["enabled"] for r in common["common"])
    assert common["rule_suggestion"] == []  # nothing to suggest on a fresh install
    wl = next(r for r in common["common"] if r["type"] == "tag_whitelist")
    assert {"COMPILATION", "ARTISTSORT", "ALBUMARTISTSORT"} <= set(wl["params"]["tags"])
    assert [r["type"] for r in SEED_COMMON].count("sort_tags") == 1


def _existing_install(client):
    """Make the database look like one from before 17.5: no new rules, suggestion not handled yet."""
    from flacflow.core.export import profiles as prof

    with Session(client.app.state.engine) as s:
        for r in s.exec(select(Rule).where(Rule.type.in_(["compilation", "sort_tags"]))).all():  # type: ignore[attr-defined]
            s.delete(r)
        s.commit()
        prof.set_setting(s, "suggest_sort_compilation_dismissed", False)


def test_suggestion_add_for_existing_install(client):
    _existing_install(client)
    assert client.get("/api/providers").json()["rule_suggestion"] == ["sort_tags", "compilation"]
    r = client.post("/api/pipeline/suggestion/add")
    assert r.status_code == 200
    assert {x["type"] for x in r.json()} == {"compilation", "sort_tags"}
    data = client.get("/api/providers").json()
    types = [x["type"] for x in data["common"]]
    assert types.index("tag_whitelist") < types.index("compilation") < types.index("sort_tags") < types.index("compute_totals")
    assert data["rule_suggestion"] == []
    assert all(x["enabled"] for x in data["common"])
    assert [x["position"] for x in data["common"]] == list(range(len(types)))
    # asking again adds nothing
    assert client.post("/api/pipeline/suggestion/add").json() == []


def test_suggestion_dismiss_is_remembered(client):
    _existing_install(client)
    assert client.get("/api/providers").json()["rule_suggestion"]
    assert client.post("/api/pipeline/suggestion/dismiss").status_code == 204
    data = client.get("/api/providers").json()
    assert data["rule_suggestion"] == []
    assert "sort_tags" not in [r["type"] for r in data["common"]]  # dismissing adds nothing


def test_suggestion_only_lists_what_is_missing(client):
    _existing_install(client)
    with Session(client.app.state.engine) as s:
        rt = s.exec(select(Rule).where(Rule.pipeline == "common")).first()
        s.add(Rule(provider_id=None, pipeline="common", position=99, type="sort_tags", params={}))
        s.commit()
        assert missing_suggested_rules(s) == ["compilation"]
        assert [r.type for r in add_suggested_rules(s)] == ["compilation"]
        assert rt is not None


# ------------------------------------------------------------------ {compilation}


def test_compilation_template_variable():
    cond = "{compilation?Compilations/}{album}"
    yes = TemplateContext(tags={"COMPILATION": ["1"], "ALBUM": ["Mix"]})
    no = TemplateContext(tags={"ALBUM": ["Solo"]})
    zero = TemplateContext(tags={"COMPILATION": ["0"], "ALBUM": ["Solo"]})
    assert render_text(cond, yes).text == "Compilations/Mix"
    assert render_text(cond, no).text == "Solo" and render_text(cond, zero).text == "Solo"
    assert render_text("{compilation}", TemplateContext(tags={"COMPILATION": ["true"]})).text == "1"
    parse(cond)  # a known variable: no validation error


# ------------------------------------------------------------------ DR, true peak, clipping

SR = 44100


def stereo(x):
    return np.round(np.clip(x, -1, 1) * 2147483647).astype(np.int32)[:, None].repeat(2, axis=1)


def test_dr_of_a_sine_is_zero_by_the_meter_convention():
    # rms (x sqrt 2) of a sine equals its peak: 20 log10(P2 / RMS_top) = 0, at any level
    t = np.arange(SR * 10) / SR
    for level in (0.5, 0.1):
        r = dynamics.measure_samples(stereo(level * np.sin(2 * np.pi * 997 * t)), SR, 24)
        assert r["dr"] == 0 and r["dr_channels"] == pytest.approx([0, 0], abs=0.05)
        assert r["peak_db"] == pytest.approx(20 * np.log10(level), abs=0.01)


def test_dr_of_noise_matches_the_crest_factor():
    n = np.random.default_rng(7).normal(0, 0.1, SR * 30)
    r = dynamics.measure_samples(stereo(n), SR, 24, chunk_frames=100_000)
    # steady noise: RMS_top ~ sqrt(2) * sigma, P2 = block peak (about 4.5 sigma in 3 s)
    assert 9 <= r["dr"] <= 12


def test_dr_orders_dynamic_above_compressed():
    rng = np.random.default_rng(3)
    base = rng.normal(0, 1, SR * 30)
    burst = np.zeros(SR * 30)
    for k in range(30):  # a 10 ms transient every second on a quiet bed
        burst[k * SR : k * SR + 441] = rng.normal(0, 0.5, 441)
    dynamic = np.clip(0.05 * base + burst, -0.95, 0.95)  # quiet bed with sharp peaks
    compressed = np.clip(0.2 * base, -0.9, 0.9)  # steady and loud
    brickwalled = np.clip(0.5 * base, -0.6, 0.6)  # squashed against the ceiling
    dr = {
        k: dynamics.measure_samples(stereo(v), SR, 24)["dr"]
        for k, v in [("dynamic", dynamic), ("compressed", compressed), ("brickwalled", brickwalled)]
    }
    assert dr["dynamic"] > dr["compressed"] > dr["brickwalled"], dr
    assert dr["dynamic"] >= 15 and dr["brickwalled"] <= 2, dr


def test_dr_top_blocks_and_second_peak():
    # three loud 3 s blocks of a sine at 0.5, then 12 quiet ones at 0.05 and a single 0.9 spike:
    # the spike is the highest peak, the second highest (0.5) is the reference
    t = np.arange(SR * 3) / SR
    loud = 0.5 * np.sin(2 * np.pi * 440 * t)
    quiet = 0.05 * np.sin(2 * np.pi * 440 * t)
    x = np.concatenate([loud] * 3 + [quiet] * 12)
    x[SR * 40] = 0.9
    r = dynamics.measure_samples(stereo(x), SR, 24)
    # top 20 % of 15 blocks = 3 blocks (the loud ones), RMS_top = 0.5; P2 = 0.5 -> DR 0
    assert r["blocks"] == 15 and r["dr"] == 0
    assert r["peak_db"] == pytest.approx(20 * np.log10(0.9), abs=0.01)


def test_short_tail_does_not_count_for_dr_but_a_short_track_still_measures():
    t = np.arange(int(SR * 1.5)) / SR
    r = dynamics.measure_samples(stereo(0.3 * np.sin(2 * np.pi * 300 * t)), SR, 24)
    assert r["blocks"] == 1 and r["dr"] == 0
    full = np.concatenate([0.3 * np.sin(2 * np.pi * 300 * np.arange(SR * 3) / SR), np.full(SR, 0.9)])
    r2 = dynamics.measure_samples(stereo(full), SR, 24)
    assert r2["blocks"] == 1 and r2["peak_db"] == pytest.approx(20 * np.log10(0.9), abs=0.01)  # tail peak counts


def test_silence_has_no_dr():
    r = dynamics.measure_samples(np.zeros((SR * 4, 2), dtype=np.int32), SR, 24)
    assert r["dr"] is None and r["true_peak_db"] is None and r["clipped_runs"] == 0


def test_true_peak_sees_the_intersample_peak():
    # a sine at fs/4 with a 45 degree phase has samples at +-0.707 A but peaks at A between them
    u = np.arange(SR * 4)
    x = 0.9 * np.sin(2 * np.pi * u / 4 + np.pi / 4)
    r = dynamics.measure_samples(stereo(x), SR, 24)
    assert r["peak_db"] == pytest.approx(20 * np.log10(0.9 * np.sqrt(0.5)), abs=0.02)
    assert r["true_peak_db"] == pytest.approx(20 * np.log10(0.9), abs=0.1)
    assert r["true_peak_db"] > r["peak_db"] + 2.5
    # a plain low-frequency sine: true peak = sample peak (within a hair)
    t = np.arange(SR * 4) / SR
    r2 = dynamics.measure_samples(stereo(0.5 * np.sin(2 * np.pi * 220 * t)), SR, 24)
    assert r2["true_peak_db"] == pytest.approx(r2["peak_db"], abs=0.05)


def test_clipping_runs_counted_once_across_chunks():
    t = np.arange(SR * 10) / SR
    x = np.clip(1.5 * np.sin(2 * np.pi * 100 * t), -1, 1)  # 2 clipped plateaus per cycle
    expected = 2 * 100 * 10 * 2  # runs per channel x 2 channels
    for chunk in (None, 77_777, 1_000, 99_999):
        r = dynamics.measure_samples(stereo(x), SR, 16, chunk_frames=chunk)
        assert r["clipped_runs"] == pytest.approx(expected, abs=4), chunk  # (a plateau cut by the end)
    # two consecutive full-scale samples are not a run, three are
    two = np.zeros(SR * 3)
    two[100:102] = 1.0
    assert dynamics.measure_samples(stereo(two), SR, 24)["clipped_runs"] == 0
    two[100:103] = 1.0
    assert dynamics.measure_samples(stereo(two), SR, 24)["clipped_runs"] == 2  # both channels
    assert dynamics.measure_samples(stereo(two * 0.99), SR, 24)["clipped_runs"] == 0


def test_clipping_uses_the_nominal_bit_depth():
    # a 16-bit file whose peaks sit at 0x7FFF (in the s32 domain 0x7FFF0000)
    x = np.zeros((SR * 3, 1), dtype=np.int32)
    x[500:504, 0] = 32767 << 16
    assert dynamics.measure_samples(x, SR, 16)["clipped_runs"] == 1
    assert dynamics.measure_samples(x, SR, 24)["clipped_runs"] == 0  # not full scale for 24 bit


def test_album_levels_aggregation_and_old_entries():
    new = lambda dr, tp, runs: {"levels": {"dr": dr, "true_peak_db": tp, "clipped_runs": runs}}  # noqa: E731
    out = dynamics.album_levels([new(10, -1.0, 0), new(7, 0.6, 25), new(None, None, 0), {"verdict": "cd_ok"}, None])
    assert out["dr"] == 9  # 8.5 rounds half up; the track without a DR is ignored
    assert out["dr_tracks"] == 2 and out["worst_tp_db"] == 0.6
    assert out["tp_over_tracks"] == 1 and out["clip_tracks"] == 1 and out["worst_clip_runs"] == 25
    empty = dynamics.album_levels([{"verdict": "cd_ok"}, None])
    assert empty["dr"] is None and empty["worst_tp_db"] is None and empty["dr_tracks"] == 0


# ---- through ffmpeg and the job


@pytest.fixture
def levels_lib(settings):
    s = settings.source / "Acquisti"
    t = np.arange(SR * 7) / SR
    hot = np.clip(1.6 * np.sin(2 * np.pi * 100 * t), -1, 1) 
    quiet = 0.2 * np.sin(2 * np.pi * 330 * t)
    for name, x in (("Hot/01 a.flac", hot), ("Quiet/01 b.flac", quiet)):
        p = synth.write_flac(s / name, np.stack([x, x], axis=1), SR, 16)
        f = FLAC(p)
        f.tags["ALBUM"] = p.parent.name
        f.tags["TITLE"] = p.stem
        f.save()
    return s


def test_analysis_job_stores_levels_and_album_warnings(client, levels_lib):
    open_ws(client)
    client.post("/api/analysis/run", json={"all": True})
    st = wait_analysis(client)
    assert st["summary"]["done"] == 2
    tr = {t["filename"]: t for t in client.get("/api/tracks").json()["tracks"]}
    hot = tr["01 a.flac"]["analysis"]["data"]
    assert hot["version"] == 2 and hot["levels"]["clipped_runs"] > 10
    quiet = tr["01 b.flac"]["analysis"]["data"]["levels"]
    assert quiet["dr"] == 0 and quiet["clipped_runs"] == 0 and quiet["true_peak_db"] < 0
    albums = {a["name"]: a for a in client.get("/api/albums").json()}
    assert albums["Hot"]["analysis"]["levels"]["dr_tracks"] == 1
    assert albums["Quiet"]["analysis"]["levels"]["worst_tp_db"] == quiet["true_peak_db"]
    msgs = [(f["key"], f["message"]) for f in albums["Hot"]["findings"]]
    assert any(k == "clipping" and "clipping" in m for k, m in msgs), msgs
    assert not [f for f in albums["Quiet"]["findings"] if f["key"] in ("true_peak", "clipping")]
    assert all(f["tier"] == "note" and f["scope"] == "tracks" and f["track_ids"] for f in albums["Hot"]["findings"] if f["key"] == "clipping")


def test_true_peak_warning_above_zero_dbtp(client, settings):
    s = settings.source / "Acquisti"
    u = np.arange(SR * 4)
    # every sample stays under full scale (+-0.955) but the waveform between them peaks above 0 dBTP
    x = 1.35 * np.sin(2 * np.pi * u / 4 + np.pi / 4)
    assert np.max(np.abs(x)) < 1.0
    p = synth.write_flac(s / "Peak" / "01 p.flac", np.stack([x, x], axis=1), SR, 24)
    f = FLAC(p)
    f.tags["ALBUM"] = "Peak"
    f.save()
    open_ws(client)
    client.post("/api/analysis/run", json={"all": True})
    wait_analysis(client)
    a = next(a for a in client.get("/api/albums").json() if a["name"] == "Peak")
    assert a["analysis"]["levels"]["worst_tp_db"] > 0
    assert any("dBTP" in f["message"] for f in a["findings"] if f["key"] == "true_peak")


def test_old_analysis_entries_show_no_levels(client, levels_lib):
    open_ws(client)
    client.post("/api/analysis/run", json={"all": True})
    wait_analysis(client)
    from flacflow.db.models import Track

    with Session(client.app.state.engine) as s:
        for t in s.exec(select(Track)).all():
            d = dict(t.analysis_data)
            d.pop("levels")
            d["version"] = 1
            t.analysis_data = d
            s.add(t)
        s.commit()
    albums = client.get("/api/albums").json()
    assert all(a["analysis"]["levels"]["dr"] is None and a["analysis"]["levels"]["worst_tp_db"] is None for a in albums)
    assert not [f for a in albums for f in a["findings"] if f["key"] in ("true_peak", "clipping")]
    tid = client.get("/api/tracks").json()["tracks"][0]["id"]
    mgr = client.app.state.analysis
    # an entry of an older version is not a valid cache: the next plain run recomputes it, once
    assert mgr.enqueue([tid], force=False) == 1
    wait_analysis(client)
    assert mgr.enqueue([tid], force=False) == 0  # now it is cached again
    tr = next(t for t in client.get("/api/tracks").json()["tracks"] if t["id"] == tid)["analysis"]["data"]
    assert tr["version"] == 2 and "levels" in tr


def test_measure_file_decode_matches_in_memory(tmp_path):
    t = np.arange(SR * 7) / SR
    x = np.stack([0.4 * np.sin(2 * np.pi * 440 * t), 0.2 * np.sin(2 * np.pi * 220 * t)], axis=1)
    p = synth.write_flac(tmp_path / "x.flac", x, SR, 24)
    r = dynamics.measure_file(p, SR, 24, 2)
    assert r["blocks"] == 2 and r["dr"] == 0
    assert r["peak_db"] == pytest.approx(20 * np.log10(0.4), abs=0.01)


# ------------------------------------------------------------------ cover checks and crop


def pic_bytes(size, fmt="JPEG"):
    buf = io.BytesIO()
    Image.new("RGB", size, (30, 90, 160)).save(buf, fmt)
    return buf.getvalue()


def cover_album(settings, make_flac, name, size, n=2, fmt="JPEG"):
    data = pic_bytes(size, fmt)
    for i in range(1, n + 1):
        p = make_flac(settings.source / "Acquisti" / name / f"{i:02d} t.flac", [("ARTIST", "X"), ("ALBUM", name), ("TITLE", f"t{i}")])
        f = FLAC(p)
        pic = Picture()
        pic.type, pic.mime, pic.data = 3, "image/jpeg" if fmt == "JPEG" else "image/png", data
        pic.width, pic.height, pic.depth = size[0], size[1], 24
        f.add_picture(pic)
        f.save()


def warnings_of(client, name, rule=("cover_small", "cover_not_square")):
    a = next(a for a in client.get("/api/albums").json() if a["name"] == name)
    return [f for f in a["findings"] if f["key"] in rule]


def test_cover_warnings_small_and_not_square(client, settings, make_flac):
    cover_album(settings, make_flac, "Ok", (600, 600))
    cover_album(settings, make_flac, "Small", (400, 400))
    cover_album(settings, make_flac, "Wide", (800, 600))
    cover_album(settings, make_flac, "Nearly", (1000, 1015))  # ratio 0.985: inside the tolerance
    open_ws(client)
    assert warnings_of(client, "Ok") == [] and warnings_of(client, "Nearly") == []
    small = warnings_of(client, "Small")
    assert len(small) == 1 and "400×400" in small[0]["message"] and "500" in small[0]["message"]
    assert small[0]["tier"] == "note" and small[0]["action"]["type"] == "review" and small[0]["action"]["review_kind"] == "cover"
    wide = warnings_of(client, "Wide")
    assert len(wide) == 1 and "non quadrata" in wide[0]["message"]
    act = wide[0]["action"]
    assert act["type"] == "apply" and act["endpoint"] == "/api/tracks/pictures/crop"
    assert act["params"]["hash"] and len(act["params"]["track_ids"]) == 2 == len(wide[0]["track_ids"])
    assert wide[0]["scope"] == "tracks"


def test_cover_min_side_setting(client, settings, make_flac):
    cover_album(settings, make_flac, "Small", (400, 400))
    open_ws(client)
    g = client.get("/api/settings/general").json()
    assert g["cover_min_side"] == 500 and g["default_cover_min_side"] == 500
    assert client.put("/api/settings/general", json={"cover_min_side": 300}).json()["cover_min_side"] == 300
    assert warnings_of(client, "Small") == []
    client.put("/api/settings/general", json={"cover_min_side": 450})
    assert "450" in warnings_of(client, "Small")[0]["message"]
    client.put("/api/settings/general", json={"cover_min_side": 0})
    assert warnings_of(client, "Small") == []  # 0 = no size check
    assert client.put("/api/settings/general", json={"cover_min_side": -1}).status_code == 400
    assert client.put("/api/settings/general", json={"cover_min_side": 20000}).status_code == 400


def test_cover_warnings_only_for_embedded_front_covers(client, library):
    open_ws(client)
    albums = {a["name"]: a for a in client.get("/api/albums").json()}
    assert not [f for f in albums["Blue"]["findings"] if f["key"] in ("cover_small", "cover_not_square")]  # cover.jpg only
    # the 64x64 embedded covers of "Night" are square but small
    assert [f["message"] for f in albums["Night"]["findings"] if f["key"] in ("cover_small", "cover_not_square")] == [
        "Copertina piccola: 64×64 px (minimo 500 px)"
    ]


def track_pics(client, name):
    a = next(a for a in client.get("/api/albums").json() if a["name"] == name)
    return client.get(f"/api/albums/{a['id']}/tracks").json()["tracks"]


def test_crop_endpoint_default_centred_square_and_undo(client, settings, make_flac):
    cover_album(settings, make_flac, "Wide", (800, 600))
    before = hash_tree(settings.source)
    open_ws(client)
    tracks = track_pics(client, "Wide")
    ids = [t["id"] for t in tracks]
    orig = tracks[0]["pictures"][0]
    r = client.post("/api/tracks/pictures/crop", json={"track_ids": ids[:1], "whole_album": True})
    assert r.status_code == 200, r.text
    new = r.json()["picture"]
    assert (new["width"], new["height"]) == (600, 600) and new["hash"] != orig["hash"]
    for t in track_pics(client, "Wide"):
        assert t["pictures"][0]["hash"] == new["hash"] and t["pictures"][0]["type"] == 3
        assert t["original_pictures"][0]["hash"] == orig["hash"]  # the original is untouched
        assert t["pictures_modified"]
    assert warnings_of(client, "Wide") == [] or "non quadrata" not in warnings_of(client, "Wide")[0]["message"]
    # the new cover is a real image of the right size, served by the app
    img = Image.open(io.BytesIO(client.get(f"/api/pictures/{new['hash']}?size=0").content))
    assert img.size == (600, 600)
    # undo restores the original cover (and the warning)
    assert client.post("/api/workspace/undo").status_code == 200
    for t in track_pics(client, "Wide"):
        assert t["pictures"][0]["hash"] == orig["hash"] and not t["pictures_modified"]
    assert any("non quadrata" in w["message"] for w in warnings_of(client, "Wide"))
    assert hash_tree(settings.source) == before  # sources never change


def test_crop_endpoint_box_resize_and_png(client, settings, make_flac):
    cover_album(settings, make_flac, "Png", (500, 400), n=1, fmt="PNG")
    open_ws(client)
    t = track_pics(client, "Png")[0]
    r = client.post(
        "/api/tracks/pictures/crop",
        json={"track_ids": [t["id"]], "hash": t["pictures"][0]["hash"], "x": 50, "y": 0, "size": 400, "resize": 300},
    )
    assert r.status_code == 200
    new = r.json()["picture"]
    assert (new["width"], new["height"]) == (300, 300) and new["mime"] == "image/png"


def test_crop_endpoint_validation(client, settings, make_flac):
    cover_album(settings, make_flac, "Wide", (800, 600), n=1)
    open_ws(client)
    t = track_pics(client, "Wide")[0]
    ids = [t["id"]]
    bad = [
        {"track_ids": ids, "x": 0, "y": 0, "size": 700},  # beyond the image
        {"track_ids": ids, "x": 700, "y": 0, "size": 200},
        {"track_ids": ids, "x": -1, "y": 0, "size": 200},
        {"track_ids": ids, "x": 0, "y": 0, "size": 4},  # too small
        {"track_ids": ids, "x": 0, "y": 0, "size": 200, "resize": 400},  # no upscaling
        {"track_ids": ids, "hash": "0" * 64},  # unknown picture
    ]
    for body in bad:
        assert client.post("/api/tracks/pictures/crop", json=body).status_code == 400, body
    assert client.post("/api/tracks/pictures/crop", json={"track_ids": ids, "x": 1}).status_code == 422
    assert client.get("/api/history").status_code == 200
    assert track_pics(client, "Wide")[0]["pictures_modified"] is False


def test_crop_one_changeset_for_a_whole_album(client, settings, make_flac):
    cover_album(settings, make_flac, "Wide", (800, 600), n=3)
    open_ws(client)
    ids = [t["id"] for t in track_pics(client, "Wide")]
    r = client.post("/api/tracks/pictures/crop", json={"track_ids": ids})
    assert r.json()["changeset"]["label"]
    client.post("/api/workspace/undo")  # ONE undo step reverts all three tracks
    assert not any(t["pictures_modified"] for t in track_pics(client, "Wide"))
    # the cropped blob is shared: the same crop gives the same picture
    c1 = client.post("/api/tracks/pictures/crop", json={"track_ids": ids}).json()["picture"]["hash"]
    assert {t["pictures"][0]["hash"] for t in track_pics(client, "Wide")} == {c1}


def test_crop_square_function_pure():
    from flacflow.core.covers import CoverError, CropBox, crop_square

    src = pic_bytes((300, 200))
    out = Image.open(io.BytesIO(crop_square(src, None)))
    assert out.size == (200, 200) and out.format == "JPEG"
    out = Image.open(io.BytesIO(crop_square(src, CropBox(100, 0, 200), 100)))
    assert out.size == (100, 100)
    with pytest.raises(CoverError):
        crop_square(src, CropBox(150, 0, 200))
    with pytest.raises(CoverError):
        crop_square(b"junk", None)
    assert re.fullmatch(r"[a-z]+", "ok") and jpeg_bytes()  # (helpers import)


def test_measure_file_true_peak_comes_from_ebur128(tmp_path):
    # 0.9 sine at fs/4, 45 degree phase: samples reach 0.636 (-3.9 dBFS), the waveform 0.9 (-0.9 dBTP)
    u = np.arange(SR * 4)
    x = 0.9 * np.sin(2 * np.pi * u / 4 + np.pi / 4)
    p = synth.write_flac(tmp_path / "isp.flac", np.stack([x, x], axis=1), SR, 24)
    r = dynamics.measure_file(p, SR, 24, 2)
    assert r["peak_db"] == pytest.approx(-3.93, abs=0.02)
    assert r["true_peak_db"] > r["peak_db"] + 2.5  # the intersample peak is far above the sample peak
    assert r["true_peak_db"] == pytest.approx(-0.9, abs=0.8)  # (ebur128: one decimal, BS.1770 tolerance about 0.5 dB)


def test_parse_true_peak():
    ok = "Summary:\n\n  Integrated loudness:\n    I:         -20.0 LUFS\n\n  True peak:\n    Peak:        -1.2 dBFS\n"
    assert dynamics.parse_true_peak(ok) == -1.2
    assert dynamics.parse_true_peak(ok.replace("-1.2", "-inf")) is None
    assert dynamics.parse_true_peak("nothing here") is None


def test_cover_min_side_travels_in_the_settings_file(client):
    client.put("/api/settings/general", json={"cover_min_side": 640})
    doc = client.get("/api/settings/file").json()
    assert doc["general"]["cover_min_side"] == 640
    client.put("/api/settings/general", json={"cover_min_side": 100})
    r = client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"})
    assert r.status_code == 200, r.text
    assert client.get("/api/settings/general").json()["cover_min_side"] == 640
    bad = {**doc, "general": {**doc["general"], "cover_min_side": "big"}}
    assert client.post("/api/settings/file/preview", json={"document": bad, "mode": "replace"}).json()["errors"]
