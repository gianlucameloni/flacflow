from test_library import add, index, refresh, tagged


def test_decisions_survive_reindex_and_favorites_are_private(client, settings, make_flac):
    root = settings.export_flac / "Collection"
    for name in ("Spectrum", "Spectrum (Expanded Edition)", "Spectrum (2024 Remaster)"):
        tagged(make_flac, root / name / "01.flac", title=name, album=name)
    folder = add(client, root)
    albums = {row["title"]: row["id"] for row in index(client)["items"]}
    aid, other, remaster = [albums[n] for n in ("Spectrum", "Spectrum (Expanded Edition)", "Spectrum (2024 Remaster)")]
    url = f"/api/library/albums/{aid}/editions"

    def choices(profile=1):
        response = client.get(url, params={"profile_id": profile})
        assert response.status_code == 200, response.text
        return {r["id"]: r for r in response.json()["items"]}

    def choose(action, target=other):
        response = client.post(url, json={"other": target, "action": action})
        assert response.status_code == 200, response.text

    assert choices()[other]["state"] == "suggestion"
    choose("reject")
    assert choices()[other]["state"] == "rejected"
    choose("restore")
    choose("edition")
    choose("quality", remaster)
    rows = choices()
    assert rows[aid]["edition"] == rows[remaster]["edition"] != rows[other]["edition"]
    choose("prefer")
    assert choices()[other]["preferred"]
    second = client.post("/api/library/listeners", json={"name": "Anna"}).json()["id"]
    assert not any(r["preferred"] for r in choices(second).values())
    (root / "Spectrum (Expanded Edition)").rename(root / "Moved")
    assert refresh(client, folder)["status"] == "done"
    preferred = next(r for r in choices().values() if r["preferred"])
    assert preferred["available"] and preferred["folder"].endswith("Moved")
    choose("separate", preferred["id"])
    assert choices()[preferred["id"]]["state"] == "rejected"
    assert not any(r["preferred"] for r in choices().values())


def test_unavailable_favorite_never_falls_back_or_relinks_to_ambiguous_copies(client, settings, make_flac):
    import shutil

    root = settings.export_flac
    tagged(make_flac, root / "One" / "01.flac", album="Spectrum")
    tagged(make_flac, root / "Two" / "01.flac", album="Spectrum (Expanded Edition)")
    add(client, root / "One")
    folder = add(client, root / "Two")
    aid, other = [r["id"] for r in sorted(index(client)["items"], key=lambda r: r["title"])]
    url = f"/api/library/albums/{aid}/editions"
    for action in ("edition", "prefer"):
        assert client.post(url, json={"other": other, "action": action}).is_success
    assert client.delete(f"/api/library/folders/{folder}").is_success

    def preferred():
        [choice] = [r for r in client.get(url).json()["items"] if r["preferred"]]
        return choice

    assert not preferred()["available"] and preferred()["id"] is None
    for name in ("Copy1", "Copy2"):
        shutil.copytree(root / "Two", root / "Moved" / name)
    folder = add(client, root / "Moved")
    assert preferred()["id"] is None
    shutil.rmtree(root / "Moved" / "Copy2")
    refresh(client, folder)
    assert preferred()["available"] and preferred()["id"] != other


def test_grouped_search_opens_only_the_edition_with_the_bonus(client, settings, make_flac):
    root = settings.export_flac / "Collection"
    for name in ("Spectrum", "Spectrum (Expanded Edition)"):
        tagged(make_flac, root / name / "01.flac", title="Opening", album=name)
    tagged(make_flac, root / name / "02.flac", title="Encore", album=name, TRACKNUMBER="2")
    add(client, root)
    aid, other = [r["id"] for r in sorted(index(client)["items"], key=lambda r: r["title"])]
    url = f"/api/library/albums/{aid}/editions"
    for action, target in (("edition", other), ("prefer", aid)):
        assert client.post(url, json={"other": target, "action": action}).is_success
    assert index(client)["total"] == 2
    params = {"edition_profile": 1, "preferred_format": ""}
    result = index(client, **params, limit=1)
    assert result["total"] == 1 and result["items"][0]["id"] == aid
    assert result["items"][0]["edition_count"] == 2
    assert index(client, **params, q="Encore")["items"][0]["id"] == other
    for term, expected in (("", ["Opening"]), ("Encore", ["Opening", "Encore"])):
        queued = client.post("/api/library/queue", json={**params, "scope": "albums", "q": term}).json()
        assert [row["title"] for row in queued["items"]] == expected


def test_spectrum_three_editions_four_copies(client, settings, make_flac):
    from pathlib import Path

    from mutagen.flac import FLAC

    root = settings.export_flac / "Collection"
    for folder, label in (("CD", ""), ("HD", ""), ("Bonus", " (Expanded Edition)"), ("New", " (2024 Remaster)")):
        path = tagged(make_flac, root / folder / "01.flac", album="Spectrum" + label, title="Opening" + label)
        if folder == "HD":
            audio = FLAC(path)
            audio.info.sample_rate = 96000
            audio.info.bits_per_sample = 24
            audio.save()
    add(client, root)
    ids = {Path(row["folder"]).name: row["id"] for row in index(client)["items"]}
    url = f"/api/library/albums/{ids['CD']}/editions"
    for action, folder in (("quality", "HD"), ("edition", "Bonus"), ("edition", "New"), ("prefer", "HD")):
        assert client.post(url, json={"other": ids[folder], "action": action}).is_success
    [card] = index(client, edition_profile=1)["items"]
    assert (card["edition_count"], card["copy_count"], card["id"]) == (3, 4, ids["HD"])
    choices = {row["id"]: row for row in client.get(url).json()["items"]}
    assert choices[ids["HD"]]["quality"] == ["24/96"]
    assert choices[ids["CD"]]["quality"] == ["16/44.1"]
    assert choices[ids["HD"]]["edition"] == choices[ids["CD"]]["edition"]


def test_exact_edition_phrases_keep_the_original_spelling():
    from flacflow.core.editions import family_key, split_title

    for suffix in ("Complete Works", "Tour Edition", "Director’s Cut", "Extended Edition", "Bonus Track Version",
                   "Platinum Edition", "Ultimate Edition", "Definitive Edition", "Anniversary Deluxe Edition"):
        for title in (f"= ({suffix})", f"= [{suffix}]", f"= – {suffix}"):
            assert split_title(title) == ("=", suffix)
            assert family_key("Artist", title) == family_key("Artist", "=")
    assert split_title("A – B (Tour Edition)") == ("A – B", "Tour Edition")
    assert split_title("A – B – Fan-Mix", ("Fan-Mix",)) == ("A – B", "Fan-Mix")
    for title in ("Complete Works", "Director’s Cut", "LUX (2025)", "Piano (Complete Works for Piano)",
                  "Bach: Complete Works", "LUX (Complete Works) Vol. II", "LUX (Live)"):
        assert split_title(title) == (title, "")
